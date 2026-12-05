"""Interactive Brokers execution adapter (ib_async, TWS / IB Gateway).

REQUIRES: `pip install ib_async`, a running TWS/Gateway with API enabled, paper account
ports 7497 (TWS) / 4002 (Gateway). Status: implemented against ib_async's documented API;
NOT executed from the build sandbox. Uses bracket orders so stop-loss and take-profit live at
the broker. Note IdealPro's ~USD 25k minimum: smaller orders are odd lots with worse prices.
"""
from __future__ import annotations

from qcore.models import Fill, Order, OrderType, Position, utcnow

from .base import Broker, BrokerError


class IBKRBroker(Broker):
    name = "ibkr"
    supports_server_side_stops = True

    def __init__(self, host: str = "127.0.0.1", port: int = 7497, client_id: int = 18, live_guard=None) -> None:
        super().__init__()
        try:
            import ib_async  # noqa: F401
        except ImportError as exc:  # pragma: no cover
            raise BrokerError("ib_async not installed: pip install ib_async") from exc
        if port in (7496, 4001):  # live ports
            if live_guard is None:
                raise BrokerError("live IBKR ports require a LiveTradingGuard")
            live_guard.require()
        self.host, self.port, self.client_id = host, port, client_id
        self.ib = None

    async def connect(self) -> None:
        from ib_async import IB

        self.ib = IB()
        await self.ib.connectAsync(self.host, self.port, clientId=self.client_id, timeout=10)

    async def disconnect(self) -> None:
        if self.ib:
            self.ib.disconnect()

    def is_connected(self) -> bool:
        return bool(self.ib and self.ib.isConnected())

    async def submit(self, order: Order) -> str:
        from ib_async import Forex, LimitOrder, MarketOrder

        if not self.is_connected():
            raise BrokerError("not connected")
        c = Forex(order.symbol)
        action = order.side.value
        if order.stop_loss is not None and order.take_profit is not None:
            ref = order.limit_price or order.take_profit
            bracket = self.ib.bracketOrder(action, order.units, ref, order.take_profit, order.stop_loss)
            if order.order_type is OrderType.MARKET:
                bracket.parent.orderType = "MKT"
            for o in bracket:
                o.orderRef = order.client_order_id
                self.ib.placeOrder(c, o)
            return str(bracket.parent.orderId)
        ib_order = MarketOrder(action, order.units) if order.order_type is OrderType.MARKET else LimitOrder(action, order.units, order.limit_price)
        ib_order.orderRef = order.client_order_id
        trade = self.ib.placeOrder(c, ib_order)
        trade.filledEvent += lambda t: self._emit(Fill(order_id=order.order_id, symbol=order.symbol, side=order.side, units=order.units,
                                                       price=t.orderStatus.avgFillPrice, ts=utcnow(), reason="entry"), None)
        return str(trade.order.orderId)

    async def cancel(self, order_id: str) -> bool:
        for t in self.ib.openTrades():
            if str(t.order.orderId) == order_id:
                self.ib.cancelOrder(t.order)
                return True
        return False

    async def modify_protection(self, symbol, strategy_id, stop_loss=None, take_profit=None) -> bool:
        changed = False
        for t in self.ib.openTrades():
            if t.contract.symbol + t.contract.currency != symbol:
                continue
            if t.order.orderType == "STP" and stop_loss is not None:
                t.order.auxPrice = stop_loss
                self.ib.placeOrder(t.contract, t.order)
                changed = True
            if t.order.orderType == "LMT" and take_profit is not None and t.order.parentId:
                t.order.lmtPrice = take_profit
                self.ib.placeOrder(t.contract, t.order)
                changed = True
        return changed

    async def close_position(self, symbol, strategy_id, reason="manual") -> Fill | None:
        from ib_async import Forex, MarketOrder

        for p in self.ib.positions():
            if p.contract.symbol + p.contract.currency == symbol and p.position:
                self.ib.placeOrder(Forex(symbol), MarketOrder("SELL" if p.position > 0 else "BUY", abs(p.position)))
        return None

    async def positions(self) -> list[Position]:
        return [Position(symbol=p.contract.symbol + p.contract.currency, strategy_id="broker", units=float(p.position), avg_price=float(p.avgCost),
                         opened_at=utcnow()) for p in self.ib.positions() if p.contract.secType == "CASH" and p.position]

    async def open_orders(self) -> list[Order]:
        return []

    async def account(self) -> dict:
        vals = {v.tag: v.value for v in self.ib.accountSummary() if v.currency in ("USD", "CAD", "BASE")}
        return {"balance": float(vals.get("TotalCashValue", 0)), "equity": float(vals.get("NetLiquidation", 0)), "currency": "BASE"}
