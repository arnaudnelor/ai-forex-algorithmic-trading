"""OANDA v20 execution adapter.

REQUIRES: QF_OANDA_TOKEN, QF_OANDA_ACCOUNT_ID. Defaults to the PRACTICE environment
(api-fxpractice.oanda.com). The live endpoint is only reachable through LiveTradingGuard.
Status: implemented from OANDA's public v20 REST documentation; NOT executed against OANDA
from the build sandbox (no credentials, no outbound network). Validate on a practice account:
  1) create a free practice account, 2) generate an API token in the hub,
  3) run tests/integration/test_oanda_practice.py with the env vars set.
Orders carry clientExtensions.id = our client_order_id, so duplicates are detectable on the
broker side and reconciliation can map broker trades to our orders.
"""
from __future__ import annotations

import logging

from qcore.instruments import REGISTRY, normalize_symbol
from qcore.models import Fill, Order, OrderType, Position, Side, utcnow

from .base import Broker, BrokerError

log = logging.getLogger(__name__)
URLS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}


def build_order_body(order: Order) -> dict:
    inst = REGISTRY.get(order.symbol)
    units = int(order.units) * order.side.sign
    body: dict = {"order": {
        "type": "MARKET" if order.order_type is OrderType.MARKET else "LIMIT",
        "instrument": inst.oanda, "units": str(units), "timeInForce": "FOK" if order.order_type is OrderType.MARKET else "GTC",
        "positionFill": "DEFAULT", "clientExtensions": {"id": order.client_order_id[:128], "tag": order.strategy_id[:128]},
    }}
    o = body["order"]
    if order.order_type is OrderType.LIMIT:
        o["price"] = f"{order.limit_price:.{inst.price_precision}f}"
    if order.stop_loss is not None:
        o["stopLossOnFill"] = {"price": f"{order.stop_loss:.{inst.price_precision}f}", "timeInForce": "GTC"}
    if order.take_profit is not None:
        o["takeProfitOnFill"] = {"price": f"{order.take_profit:.{inst.price_precision}f}", "timeInForce": "GTC"}
    if order.trailing_stop_pips:
        o["trailingStopLossOnFill"] = {"distance": f"{inst.from_pips(order.trailing_stop_pips):.{inst.price_precision}f}"}
    return body


def parse_positions(payload: dict) -> list[Position]:
    out = []
    for p in payload.get("positions", []):
        sym = normalize_symbol(p["instrument"])
        for side_key, sign in (("long", 1), ("short", -1)):
            s = p.get(side_key, {})
            units = float(s.get("units", 0))
            if units:
                out.append(Position(symbol=sym, strategy_id="broker", units=units,  # OANDA reports short units as negative avg_price=float(s.get("averagePrice", 0)),
                                    opened_at=utcnow(), unrealized_pnl=float(s.get("unrealizedPL", 0))))
    return out


class OandaBroker(Broker):
    name = "oanda"
    supports_server_side_stops = True

    def __init__(self, token: str | None, account_id: str | None, environment: str = "practice", live_guard=None) -> None:
        super().__init__()
        if not token or not account_id:
            raise BrokerError("OANDA credentials missing: set QF_OANDA_TOKEN and QF_OANDA_ACCOUNT_ID")
        if environment == "live":
            if live_guard is None:
                raise BrokerError("live environment requires a LiveTradingGuard")
            live_guard.require()
        self.base = URLS[environment]
        self.account_id = account_id
        self._headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept-Datetime-Format": "RFC3339"}
        self._client = None

    async def connect(self) -> None:
        import httpx

        self._client = httpx.AsyncClient(base_url=self.base, headers=self._headers, timeout=15)
        r = await self._client.get(f"/v3/accounts/{self.account_id}/summary")
        r.raise_for_status()

    async def disconnect(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    def is_connected(self) -> bool:
        return self._client is not None

    async def _req(self, method: str, path: str, **kw) -> dict:
        if not self._client:
            raise BrokerError("not connected")
        r = await self._client.request(method, f"/v3/accounts/{self.account_id}{path}", **kw)
        if r.status_code >= 400:
            raise BrokerError(f"OANDA {method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json()

    async def submit(self, order: Order) -> str:
        res = await self._req("POST", "/orders", json=build_order_body(order))
        if "orderCancelTransaction" in res:
            raise BrokerError(f"order cancelled by OANDA: {res['orderCancelTransaction'].get('reason')}")
        fill = res.get("orderFillTransaction")
        if fill:
            f = Fill(order_id=order.order_id, symbol=order.symbol, side=order.side, units=abs(float(fill["units"])), price=float(fill["price"]),
                     ts=utcnow(), reason="entry", strategy_id=order.strategy_id)
            self._emit(f, None)
        return res.get("orderCreateTransaction", {}).get("id", "")

    async def cancel(self, order_id: str) -> bool:
        await self._req("PUT", f"/orders/{order_id}/cancel")
        return True

    async def modify_protection(self, symbol, strategy_id, stop_loss=None, take_profit=None) -> bool:
        trades = (await self._req("GET", "/openTrades")).get("trades", [])
        inst = REGISTRY.get(symbol)
        ok = False
        for t in trades:
            if normalize_symbol(t["instrument"]) != symbol:
                continue
            body = {}
            if stop_loss is not None:
                body["stopLoss"] = {"price": f"{stop_loss:.{inst.price_precision}f}", "timeInForce": "GTC"}
            if take_profit is not None:
                body["takeProfit"] = {"price": f"{take_profit:.{inst.price_precision}f}", "timeInForce": "GTC"}
            await self._req("PUT", f"/trades/{t['id']}/orders", json=body)
            ok = True
        return ok

    async def close_position(self, symbol, strategy_id, reason="manual") -> Fill | None:
        inst = REGISTRY.get(symbol)
        await self._req("PUT", f"/positions/{inst.oanda}/close", json={"longUnits": "ALL", "shortUnits": "ALL"})
        return None

    async def positions(self) -> list[Position]:
        return parse_positions(await self._req("GET", "/openPositions"))

    async def open_orders(self) -> list[Order]:
        return []  # pending (non-protective) orders are not used by the strategies in this version

    async def account(self) -> dict:
        a = (await self._req("GET", "/summary"))["account"]
        return {"balance": float(a["balance"]), "equity": float(a["NAV"]), "currency": a["currency"], "margin_used": float(a["marginUsed"])}
