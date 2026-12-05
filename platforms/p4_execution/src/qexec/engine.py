"""ExecutionEngine: validated signal -> sized intent -> risk decision -> OMS -> broker.

Market updates flow the other way: quote/bar -> broker (fills, stops) -> ledger -> risk
surveillance -> equity snapshots -> events. Operating modes:
  SIMULATION  historical bars through SimulatedBroker.on_bar
  PAPER       live quotes through SimulatedBroker.on_quote (or a broker practice account)
  LIVE        real broker + LiveTradingGuard (disabled by default)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

from qcore.audit import AuditTrail
from qcore.bus import EventBus
from qcore.db import Repository
from qcore.fx import conversion_rate
from qcore.instruments import REGISTRY
from qcore.models import ClosedTrade, Direction, Order, OrderIntent, Quote, Side, Signal, SignalGrade, TradingMode, utcnow
from qrisk.engine import MarketState, PortfolioState, RiskEngine

from .brokers.base import Broker
from .oms import OrderManager, OrderRejected

log = logging.getLogger(__name__)


@dataclass
class ExecutionConfig:
    min_grade: tuple[SignalGrade, ...] = (SignalGrade.STRONG, SignalGrade.MODERATE)
    risk_per_trade_pct: float = 0.5
    one_position_per_symbol: bool = True
    snapshot_every_s: float = 60.0


@dataclass
class _EquityTrack:
    day: date | None = None
    day_start: float = 0.0
    peak: float = 0.0
    last_snapshot: datetime | None = None
    curve: list[tuple[datetime, float]] = field(default_factory=list)


class ExecutionEngine:
    def __init__(self, broker: Broker, oms: OrderManager, risk: RiskEngine, account_ccy: str = "USD", repo: Repository | None = None,
                 audit: AuditTrail | None = None, bus: EventBus | None = None, cfg: ExecutionConfig | None = None,
                 returns_provider=None) -> None:
        self.broker, self.oms, self.risk = broker, oms, risk
        self.account_ccy = account_ccy
        self.repo, self.audit, self.bus = repo, audit, bus
        self.cfg = cfg or ExecutionConfig()
        self.returns_provider = returns_provider  # () -> DataFrame of daily returns (for VaR/correlation)
        self.mids: dict[str, float] = {}
        self.spreads: dict[str, float] = {}
        self.eq = _EquityTrack()
        self.decisions: list[dict] = []
        oms.trade_listeners.append(self._on_trade)
        risk.set_hooks(reconcile=self.oms.reconcile, cancel_entries=self.oms.cancel_all_entries,
                       flatten=lambda r: self.oms.emergency_shutdown(r, flatten=True))

    # ------------------------------------------------------------------ state
    async def portfolio_state(self) -> PortfolioState:
        acct = await self.broker.account()
        eq = acct["equity"]
        pos = [{"symbol": p.symbol, "units": p.units, "avg_price": p.avg_price, "strategy_id": p.strategy_id} for p in await self.broker.positions()]
        return PortfolioState(equity=eq, balance=acct["balance"], day_start_equity=self.eq.day_start or eq, peak_equity=max(self.eq.peak, eq),
                              positions=pos, account_ccy=self.account_ccy)

    def market_state(self, ts: datetime | None = None) -> MarketState:
        R = self.returns_provider() if self.returns_provider else None
        return MarketState(dict(self.mids), dict(self.spreads), R, ts)

    # ------------------------------------------------------------------ signals
    async def on_signal(self, sig: Signal, now: datetime | None = None) -> Order | None:
        now = now or utcnow()
        why = None
        if sig.direction is Direction.WAIT:
            why = "WAIT signal"
        elif sig.grade not in self.cfg.min_grade:
            why = f"grade {sig.grade.value} below execution threshold"
        elif now > sig.expires_at:
            why = "signal expired"
        elif sig.stop_loss is None or sig.entry is None:
            why = "signal lacks entry/stop"
        if why is None and self.cfg.one_position_per_symbol:
            if any(p.symbol == sig.symbol for p in await self.broker.positions()):
                why = "position already open on symbol"
        if why:
            self.decisions.append({"signal_id": sig.signal_id, "action": "skip", "reason": why})
            return None
        pf = await self.portfolio_state()
        inst = REGISTRY.get(sig.symbol)
        mids = self.mids or {sig.symbol: sig.entry}
        ref = self.mids.get(sig.symbol, sig.entry)
        dist = abs(ref - sig.stop_loss)
        fx = conversion_rate(inst.quote, self.account_ccy, mids)
        units = int(pf.equity * self.cfg.risk_per_trade_pct / 100 / (dist * fx) + 1e-6) if dist > 0 else 0
        intent = OrderIntent(signal_id=sig.signal_id, strategy_id=sig.strategy_id, symbol=sig.symbol,
                             side=Side.BUY if sig.direction is Direction.BUY else Side.SELL, units=units, reference_price=ref,
                             stop_loss=sig.stop_loss, take_profit=sig.take_profit)
        decision = self.risk.pre_trade(intent, pf, self.market_state(now))
        if not decision.approved:
            self.decisions.append({"signal_id": sig.signal_id, "action": "risk_rejected", "reasons": decision.reasons})
            if self.bus:
                await self.bus.publish("orders", {"type": "RISK_REJECTED", "signal_id": sig.signal_id, "reasons": decision.reasons})
            return None
        try:
            order = await self.oms.submit(intent, decision)
        except OrderRejected as exc:
            self.decisions.append({"signal_id": sig.signal_id, "action": "oms_rejected", "reason": str(exc)})
            return None
        self.decisions.append({"signal_id": sig.signal_id, "action": "order", "order_id": order.order_id, "status": order.status.value})
        if self.bus:
            await self.bus.publish("orders", order.model_dump(mode="json"))
        return order

    async def close(self, symbol: str, strategy_id: str, reason: str = "manual") -> Order | None:
        """Risk-reducing close: still goes through risk (always approved as reduce-only) and the OMS."""
        pos = next((p for p in await self.broker.positions() if p.symbol == symbol and p.strategy_id == strategy_id), None)
        if pos is None:
            return None
        intent = OrderIntent(strategy_id=strategy_id, symbol=symbol, side=Side.SELL if pos.units > 0 else Side.BUY, units=abs(pos.units),
                             reference_price=self.mids.get(symbol), reduce_only=True)
        d = self.risk.pre_trade(intent, await self.portfolio_state(), self.market_state())
        return await self.oms.submit(intent, d)

    # ------------------------------------------------------------------ market data
    async def on_quote(self, q: Quote) -> None:
        self.mids[q.symbol] = q.mid
        self.spreads[q.symbol] = REGISTRY.get(q.symbol).to_pips(q.spread)
        await self.broker.on_quote(q)
        await self._after_market(q.ts)

    async def on_bar(self, symbol: str, ts: datetime, o: float, h: float, l: float, c: float, spread_pips: float | None = None) -> None:
        sp = spread_pips if spread_pips is not None else REGISTRY.get(symbol).assumed_spread_pips
        self.mids[symbol] = o
        self.spreads[symbol] = sp
        await self.broker.on_bar(symbol, ts, o, h, l, c, sp)  # type: ignore[attr-defined]
        self.mids[symbol] = c
        await self._after_market(ts)

    async def _after_market(self, ts: datetime) -> None:
        pf = await self.portfolio_state()
        d = ts.date()
        if self.eq.day != d:
            self.eq.day, self.eq.day_start = d, pf.equity
        self.eq.peak = max(self.eq.peak, pf.equity)
        pf.day_start_equity, pf.peak_equity = self.eq.day_start, self.eq.peak
        await self.risk.monitor(pf, self.market_state(ts))
        if self.eq.last_snapshot is None or (ts - self.eq.last_snapshot).total_seconds() >= self.cfg.snapshot_every_s:
            self.eq.last_snapshot = ts
            self.eq.curve.append((ts, pf.equity))
            if self.repo:
                self.repo.save_equity(ts, pf.balance, pf.equity, len(pf.positions), account=self.oms.mode.value.lower())

    def _on_trade(self, t: ClosedTrade) -> None:
        self.risk.on_trade_closed(t, self.eq.peak or 1.0)

    def equity_curve(self) -> pd.Series:
        if not self.eq.curve:
            return pd.Series(dtype=float)
        ts, v = zip(*self.eq.curve)
        return pd.Series(v, index=pd.DatetimeIndex(ts), name="equity")

    def execution_report(self) -> dict:
        fills = self.oms.fills
        by_sym: dict[str, list[float]] = {}
        for f in fills:
            by_sym.setdefault(f.symbol, []).append(f.slippage_pips)
        return {"fills": len(fills), "trades": len(self.oms.trades), "orders": len(self.oms.orders),
                "slippage_pips_avg": {s: round(sum(v) / len(v), 3) for s, v in by_sym.items()},
                "commission_total": round(sum(f.commission for f in fills), 2), "spread_cost_total": round(sum(f.spread_cost for f in fills), 2),
                "decisions": self.decisions[-50:]}
