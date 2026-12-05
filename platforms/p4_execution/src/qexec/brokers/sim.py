"""Simulated broker (historical simulation AND live-quote paper trading).

Shares FillSimulator + Ledger with the research lab => identical accounting.
- Quote mode (paper): market orders fill on the current quote at ask/bid + slippage;
  stops/targets/trailing are evaluated on every quote.
- Bar mode (historical simulation): market orders queued and filled at the next bar's open;
  stops/targets evaluated on bar ranges with the pessimistic same-bar rule.
`simulate_disconnect()` lets tests exercise connection-loss handling.
"""
from __future__ import annotations

import logging
from datetime import datetime

from qcore.costs import CostModel
from qcore.fillsim import BarPx, FillSimulator
from qcore.instruments import REGISTRY
from qcore.ledger import Ledger
from qcore.models import Fill, Order, OrderStatus, OrderType, Position, Quote, Side, utcnow

from .base import Broker, BrokerError

log = logging.getLogger(__name__)


class SimulatedBroker(Broker):
    name = "simulated"
    supports_server_side_stops = True  # protective orders live inside the broker

    def __init__(self, initial_balance: float = 100_000.0, account_ccy: str = "USD", cost: CostModel | None = None,
                 extra_mids: dict[str, float] | None = None) -> None:
        super().__init__()
        self.cost = cost or CostModel(account_ccy=account_ccy)
        self.fs = FillSimulator(self.cost)
        self.ledger = Ledger(initial_balance, account_ccy)
        self.quotes: dict[str, Quote] = {}
        self.mids: dict[str, float] = dict(extra_mids or {})
        self.pending: dict[str, Order] = {}  # broker order id -> order awaiting fill
        self._connected = False
        self._seq = 0
        self.now: datetime | None = None

    # ------------------------------------------------------------------ connection
    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def simulate_disconnect(self) -> None:
        self._connected = False

    def _require(self) -> None:
        if not self._connected:
            raise BrokerError("broker not connected")

    # ------------------------------------------------------------------ orders
    def _spread_pips(self, symbol: str) -> float:
        q = self.quotes.get(symbol)
        inst = REGISTRY.get(symbol)
        if q is not None and q.source not in ("replay_assumed_spread",):
            return inst.to_pips(q.ask - q.bid)
        return self.cost.spread_pips(inst)

    async def submit(self, order: Order) -> str:
        self._require()
        self._seq += 1
        bid = f"SIM-{self._seq:08d}"
        order.broker_order_id = bid
        order.status = OrderStatus.SUBMITTED
        q = self.quotes.get(order.symbol)
        if order.order_type is OrderType.MARKET and q is not None and q.source != "bar_close":
            self._fill_market(order, q)  # paper: fill on the live quote
        else:  # historical bar mode (last price is a bar CLOSE): queue -> filled at the NEXT bar's open (no look-ahead)
            self.pending[bid] = order
        return bid

    def _fill_market(self, order: Order, q: Quote) -> None:
        inst = REGISTRY.get(order.symbol)
        spread_pips = inst.to_pips(q.ask - q.bid)
        px, touch = self.fs.market_fill_price(inst, order.side, q.mid, spread_pips)
        self._book(order, px, touch, q.ts, spread_pips)

    def _book(self, order: Order, px: float, touch: float, ts: datetime, spread_pips: float) -> None:
        inst = REGISTRY.get(order.symbol)
        existing = self.ledger.position(order.symbol, order.strategy_id)
        is_exit = existing is not None and (existing.units > 0) != (order.side is Side.BUY)
        f = Fill(order_id=order.order_id, symbol=order.symbol, side=order.side, units=order.units, price=px, ts=ts,
                 reason="exit" if is_exit else "entry", expected_price=touch, slippage_pips=abs(inst.to_pips(px - touch)))
        risk = None
        if order.stop_loss is not None and not is_exit:
            from qcore.fx import conversion_rate

            risk = order.units * abs(px - order.stop_loss) * conversion_rate(inst.quote, self.ledger.account_ccy, self.mids)
        tr = self.ledger.apply_fill(f, order.strategy_id, self.mids, self.cost, spread_pips, order.stop_loss, order.take_profit,
                                    order.trailing_stop_pips, risk)
        order.status, order.filled_units, order.avg_fill_price, order.updated_at = OrderStatus.FILLED, order.units, px, ts
        self.pending.pop(order.broker_order_id or "", None)
        self._emit(f, tr)

    async def cancel(self, order_id: str) -> bool:
        self._require()
        o = self.pending.pop(order_id, None)
        if o:
            o.status = OrderStatus.CANCELLED
            return True
        return False

    async def modify_protection(self, symbol, strategy_id, stop_loss=None, take_profit=None) -> bool:
        self._require()
        try:
            self.ledger.update_protection(symbol, strategy_id, stop_loss, take_profit)
            return True
        except KeyError:
            return False

    async def close_position(self, symbol: str, strategy_id: str, reason: str = "manual") -> Fill | None:
        self._require()
        pos = self.ledger.position(symbol, strategy_id)
        q = self.quotes.get(symbol)
        if pos is None or q is None:
            return None
        inst = REGISTRY.get(symbol)
        side = Side.SELL if pos.units > 0 else Side.BUY
        spread_pips = inst.to_pips(q.ask - q.bid)
        px, touch = self.fs.market_fill_price(inst, side, q.mid, spread_pips)
        f = Fill(order_id=None, symbol=symbol, side=side, units=abs(pos.units), price=px, ts=q.ts, reason=reason, expected_price=touch,
                 slippage_pips=abs(inst.to_pips(px - touch)))
        tr = self.ledger.apply_fill(f, strategy_id, self.mids, self.cost, spread_pips)
        self._emit(f, tr)
        return f

    # ------------------------------------------------------------------ market data
    async def on_quote(self, q: Quote) -> None:
        self.quotes[q.symbol] = q
        self.mids[q.symbol] = q.mid
        self.now = q.ts
        for bid, o in list(self.pending.items()):
            if o.symbol != q.symbol:
                continue
            if o.order_type is OrderType.MARKET:
                self._fill_market(o, q)
            elif o.order_type is OrderType.LIMIT and o.limit_price is not None:
                if (o.side is Side.BUY and q.ask <= o.limit_price) or (o.side is Side.SELL and q.bid >= o.limit_price):
                    self._book(o, o.limit_price, o.limit_price, q.ts, REGISTRY.get(q.symbol).to_pips(q.spread))
        inst = REGISTRY.get(q.symbol)
        for (sym, sid), pos in list(self.ledger.positions.items()):
            if sym != q.symbol:
                continue
            hit = self.fs.check_exit_quote(inst, pos, q)
            if hit:
                self._exit(pos, hit.price, hit.expected_price, hit.reason, q.ts, inst.to_pips(q.spread))
            elif pos.trailing_stop_pips:
                pos.stop_loss = self.fs.trail(inst, pos, q.bid if pos.units > 0 else q.ask)

    async def on_bar(self, symbol: str, ts: datetime, o: float, h: float, l: float, c: float, spread_pips: float | None = None) -> None:
        """Historical-simulation mode: pending market orders fill at this bar's open."""
        inst = REGISTRY.get(symbol)
        sp = spread_pips if spread_pips is not None else self.cost.spread_pips(inst)
        self.mids[symbol] = o
        half = inst.from_pips(sp) / 2
        self.now = ts
        for bid, od in list(self.pending.items()):
            if od.symbol == symbol and od.order_type is OrderType.MARKET:
                px, touch = self.fs.market_fill_price(inst, od.side, o, sp)
                self._book(od, px, touch, ts, sp)
        for (sym, sid), pos in list(self.ledger.positions.items()):
            if sym != symbol:
                continue
            hit = self.fs.check_exit_bar(inst, pos, BarPx(o, h, l, c, sp))
            if hit:
                self._exit(pos, hit.price, hit.expected_price, hit.reason, ts, sp)
            elif pos.trailing_stop_pips:
                pos.stop_loss = self.fs.trail(inst, pos, h if pos.units > 0 else l)
        self.mids[symbol] = c
        self.quotes[symbol] = Quote(symbol=symbol, ts=ts, bid=c - half, ask=c + half, source="bar_close")

    def _exit(self, pos: Position, px: float, expected: float, reason: str, ts: datetime, spread_pips: float) -> None:
        inst = REGISTRY.get(pos.symbol)
        side = Side.SELL if pos.units > 0 else Side.BUY
        f = Fill(order_id=None, symbol=pos.symbol, side=side, units=abs(pos.units), price=px, ts=ts, reason=reason, expected_price=expected,
                 slippage_pips=abs(inst.to_pips(px - expected)))
        tr = self.ledger.apply_fill(f, pos.strategy_id, self.mids, self.cost, spread_pips)
        self._emit(f, tr)

    # ------------------------------------------------------------------ state
    async def positions(self) -> list[Position]:
        return self.ledger.open_positions()

    async def open_orders(self) -> list[Order]:
        return list(self.pending.values())

    async def account(self) -> dict:
        return {"balance": self.ledger.balance, "equity": self.ledger.equity(self.mids), "currency": self.ledger.account_ccy,
                "open_positions": len(self.ledger.positions), "ts": str(self.now or utcnow())}
