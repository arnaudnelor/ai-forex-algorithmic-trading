"""Order Management System.

Only path to a broker. Enforces:
  - signed RiskDecision for the exact intent (qcore.security) - no bypass possible
  - executes at most the risk-approved size
  - duplicate prevention: client_order_id derived from the signal (or intent) id; a second
    submission for the same signal is rejected (in memory and against the database)
  - LIVE mode requires the LiveTradingGuard on every order
  - persistence + audit + event publication for every state change
Also: cancellation, protection changes, reconciliation and emergency shutdown.
"""
from __future__ import annotations

import hashlib
import logging

from qcore.audit import AuditTrail
from qcore.bus import EventBus
from qcore.db import Repository
from qcore.models import ClosedTrade, Fill, Order, OrderIntent, OrderStatus, RiskDecision, TradingMode, utcnow
from qcore.security import DecisionSigner

from .brokers.base import Broker, BrokerError
from .live_guard import LiveTradingGuard

log = logging.getLogger(__name__)


class OrderRejected(RuntimeError):
    pass


class OrderManager:
    def __init__(self, broker: Broker, signer: DecisionSigner, mode: TradingMode = TradingMode.SIMULATION,
                 repo: Repository | None = None, audit: AuditTrail | None = None, bus: EventBus | None = None,
                 live_guard: LiveTradingGuard | None = None) -> None:
        if mode is TradingMode.LIVE:
            if live_guard is None:
                raise OrderRejected("LIVE mode requires a LiveTradingGuard")
            live_guard.require()
        self.broker, self.signer, self.mode = broker, signer, mode
        self.repo, self.audit, self.bus = repo, audit, bus
        self.live_guard = live_guard
        self.orders: dict[str, Order] = {}
        self._client_ids: set[str] = set()
        self.fills: list[Fill] = []
        self.trades: list[ClosedTrade] = []
        self.trade_listeners = []
        self.blocked = False
        self.expected_units: dict[tuple[str, str], float] = {}  # from our own fills, for reconciliation
        self._corr: dict[str, str] = {}  # order_id -> correlation id (signal id) for the audit trail
        self._pos_corr: dict[tuple[str, str], str] = {}  # (symbol, strategy) -> correlation of the entry
        broker.on_fill(self._on_fill)

    @staticmethod
    def client_order_id(intent: OrderIntent) -> str:
        key = f"{intent.strategy_id}|{intent.signal_id or intent.intent_id}|{intent.symbol}|{intent.side.value}|{int(intent.reduce_only)}"
        return "qf-" + hashlib.sha256(key.encode()).hexdigest()[:24]

    async def submit(self, intent: OrderIntent, decision: RiskDecision) -> Order:
        ok, why = self.signer.verify(decision, intent)
        if not ok:
            self._reject_audit(intent, f"risk verification failed: {why}")
            raise OrderRejected(f"risk verification failed: {why}")
        if self.blocked and not intent.reduce_only:
            self._reject_audit(intent, "OMS blocked (emergency shutdown)")
            raise OrderRejected("OMS blocked (emergency shutdown)")
        if self.mode is TradingMode.LIVE:
            self.live_guard.require()  # re-checked on EVERY live order (expiry, limits changes)
        cid = self.client_order_id(intent)
        if cid in self._client_ids or (self.repo and self.repo.order_by_client_id(cid)):
            self._reject_audit(intent, f"duplicate order {cid}")
            raise OrderRejected(f"duplicate order for signal/intent (client_order_id={cid})")
        units = min(float(intent.units), decision.approved_units)
        order = Order(client_order_id=cid, intent_id=intent.intent_id, decision_id=decision.decision_id, strategy_id=intent.strategy_id,
                      symbol=intent.symbol, side=intent.side, units=units, order_type=intent.order_type, limit_price=intent.limit_price,
                      stop_loss=intent.stop_loss, take_profit=intent.take_profit, trailing_stop_pips=intent.trailing_stop_pips, mode=self.mode)
        self._client_ids.add(cid)
        self.orders[order.order_id] = order
        corr = intent.signal_id or intent.intent_id
        self._corr[order.order_id] = corr
        if self.audit:
            self.audit.record("order_request", {"order": order.model_dump(mode="json")}, entity_id=order.order_id, correlation_id=corr)
        try:
            order.broker_order_id = await self.broker.submit(order)
            if order.status is OrderStatus.NEW:
                order.status = OrderStatus.SUBMITTED
        except BrokerError as exc:
            order.status, order.reject_reason = OrderStatus.REJECTED, str(exc)
            log.error("broker rejected %s: %s", order.order_id, exc)
        order.updated_at = utcnow()
        self._persist(order, corr)
        return order

    def _reject_audit(self, intent: OrderIntent, reason: str) -> None:
        if self.audit:
            self.audit.record("order_rejected", {"intent": intent.model_dump(mode="json"), "reason": reason},
                              entity_id=intent.intent_id, correlation_id=intent.signal_id or intent.intent_id)

    def _persist(self, order: Order, corr: str | None = None) -> None:
        if self.repo:
            self.repo.save_order(order)
        if self.audit:
            self.audit.record("order_status", {"order_id": order.order_id, "status": order.status.value, "broker_order_id": order.broker_order_id,
                                               "avg_fill_price": order.avg_fill_price, "reject_reason": order.reject_reason},
                              entity_id=order.order_id, correlation_id=corr)

    def _on_fill(self, f: Fill, trade: ClosedTrade | None) -> None:
        self.fills.append(f)
        o = self.orders.get(f.order_id or "")
        sid = f.strategy_id or (o.strategy_id if o else "unknown")
        key = (f.symbol, sid)
        self.expected_units[key] = self.expected_units.get(key, 0.0) + f.units * f.side.sign
        if abs(self.expected_units[key]) < 1e-9:
            self.expected_units.pop(key)
        if o:
            o.status, o.filled_units, o.avg_fill_price, o.updated_at = OrderStatus.FILLED, f.units, f.price, f.ts
            if self.repo:
                self.repo.save_order(o)
        if self.repo:
            self.repo.save_fill(f)
            if trade:
                self.repo.save_trade(trade)
        # one correlation id per trading decision: entry order -> fills -> protective exits -> closed trade
        corr = self._corr.get(f.order_id or "") or self._pos_corr.get(key)
        if corr and key not in self._pos_corr and not trade:
            self._pos_corr[key] = corr
        if trade and key not in self.expected_units:
            self._pos_corr.pop(key, None)
        if self.audit:
            self.audit.record("fill", f.model_dump(mode="json"), entity_id=f.fill_id, correlation_id=corr)
            if trade:
                self.audit.record("trade_closed", trade.model_dump(mode="json"), entity_id=trade.trade_id, correlation_id=corr)
        if trade:
            self.trades.append(trade)
            for cb in self.trade_listeners:
                cb(trade)

    async def cancel(self, order_id: str) -> bool:
        o = self.orders.get(order_id)
        if not o or o.status is not OrderStatus.SUBMITTED or not o.broker_order_id:
            return False
        ok = await self.broker.cancel(o.broker_order_id)
        if ok:
            o.status = OrderStatus.CANCELLED
            self._persist(o)
        return ok

    async def cancel_all_entries(self, reason: str = "") -> int:
        n = 0
        for o in list(self.orders.values()):
            if o.status is OrderStatus.SUBMITTED:
                n += int(await self.cancel(o.order_id))
        if self.audit:
            self.audit.record("cancel_all_entries", {"cancelled": n, "reason": reason})
        return n

    async def modify_protection(self, symbol: str, strategy_id: str, stop_loss: float | None = None, take_profit: float | None = None) -> bool:
        ok = await self.broker.modify_protection(symbol, strategy_id, stop_loss, take_profit)
        if self.audit:
            self.audit.record("protection_modified", {"symbol": symbol, "strategy_id": strategy_id, "stop_loss": stop_loss, "take_profit": take_profit, "ok": ok})
        return ok

    async def reconcile(self, reason: str = "scheduled") -> dict:
        """Compare positions implied by our own fills with what the broker reports."""
        broker_pos: dict[tuple[str, str], float] = {}
        for p in await self.broker.positions():
            broker_pos[(p.symbol, p.strategy_id)] = broker_pos.get((p.symbol, p.strategy_id), 0.0) + p.units
        diffs = []
        for k in set(broker_pos) | set(self.expected_units):
            b, e = broker_pos.get(k, 0.0), self.expected_units.get(k, 0.0)
            if abs(b - e) > 1e-6:
                diffs.append({"symbol": k[0], "strategy_id": k[1], "broker_units": b, "expected_units": e})
        res = {"ok": not diffs, "differences": diffs, "reason": reason, "ts": str(utcnow()),
               "positions": {f"{k[0]}/{k[1]}": v for k, v in broker_pos.items()}}
        if self.audit:
            self.audit.record("reconciliation", res)
        if diffs and self.bus:
            await self.bus.publish("risk.alerts", {"type": "RECONCILIATION_MISMATCH", "differences": diffs})
        return res

    async def emergency_shutdown(self, reason: str, flatten: bool = False) -> dict:
        """Block entries, cancel pending orders, optionally flatten (only if explicitly requested)."""
        self.blocked = True
        cancelled = await self.cancel_all_entries(reason)
        closed = []
        if flatten:
            for p in await self.broker.positions():
                f = await self.broker.close_position(p.symbol, p.strategy_id, "emergency")
                closed.append(p.symbol if f else f"{p.symbol}(pending)")
        rec = await self.reconcile("emergency_shutdown")
        res = {"blocked": True, "cancelled_orders": cancelled, "flattened": closed, "reconciliation_ok": rec["ok"], "reason": reason}
        if self.audit:
            self.audit.record("emergency_shutdown", res)
        if self.bus:
            await self.bus.publish("system.health", {"component": "execution", "status": "EMERGENCY_SHUTDOWN", **res})
        return res
