"""Repository: the only place SQL is written. Dialect-aware upserts (PostgreSQL & SQLite)."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Engine

from ..jsonutil import jsonable
from ..models import ClosedTrade, Fill, Order, RiskDecision, Signal, utcnow
from .engine import session_factory
from .schema import (
    BacktestRunRow,
    BarRow,
    DataQualityRow,
    EconomicEventRow,
    EquitySnapshotRow,
    FillRow,
    OrderRow,
    RiskDecisionRow,
    RiskIncidentRow,
    SignalRow,
    StrategyStatsRow,
    SystemEventRow,
    TickRow,
    TradeRow,
)


def _clean(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return jsonable(v)
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (np.floating,)):
        v = float(v)
    if isinstance(v, (np.integer,)):
        v = int(v)
    if isinstance(v, float) and v != v:
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    return v


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.Session = session_factory(engine)
        self.dialect = engine.dialect.name

    # ------------------------------------------------------------------ generic
    def _upsert(self, model: type, rows: Sequence[dict], pk: Sequence[str], chunk: int = 2000) -> int:
        if not rows:
            return 0
        table = model.__table__
        ins_mod = postgresql if self.dialect == "postgresql" else sqlite
        n = 0
        with self.engine.begin() as conn:
            for i in range(0, len(rows), chunk):
                batch = [{k: _clean(v) for k, v in r.items()} for r in rows[i : i + chunk]]
                stmt = ins_mod.insert(table).values(batch)
                upd = {c: stmt.excluded[c] for c in batch[0] if c not in pk}
                stmt = stmt.on_conflict_do_update(index_elements=list(pk), set_=upd) if upd else stmt.on_conflict_do_nothing()
                conn.execute(stmt)
                n += len(batch)
        return n

    def health(self) -> dict:
        try:
            with self.engine.connect() as conn:
                conn.execute(select(1))
            return {"ok": True, "dialect": self.dialect}
        except Exception as exc:  # pragma: no cover - depends on infra
            return {"ok": False, "dialect": self.dialect, "error": str(exc)}

    # ------------------------------------------------------------------ bars
    def upsert_bars(self, symbol: str, timeframe: str, df: pd.DataFrame, source: str, price_type: str = "mid") -> int:
        rows = []
        has_vol, has_spr = "volume" in df.columns, "spread" in df.columns
        for ts, r in zip(df.index, df.itertuples(index=False)):
            rows.append(dict(
                symbol=symbol, timeframe=timeframe, ts=ts.to_pydatetime(), open=r.open, high=r.high, low=r.low,
                close=r.close, volume=getattr(r, "volume") if has_vol else None,
                spread=getattr(r, "spread") if has_spr else None, source=source, price_type=price_type,
            ))
        return self._upsert(BarRow, rows, ["symbol", "timeframe", "ts"])

    def load_bars(self, symbol: str, timeframe: str, start: datetime | None = None, end: datetime | None = None) -> pd.DataFrame:
        stmt = select(BarRow).where(BarRow.symbol == symbol, BarRow.timeframe == timeframe)
        if start is not None:
            stmt = stmt.where(BarRow.ts >= start)
        if end is not None:
            stmt = stmt.where(BarRow.ts <= end)
        stmt = stmt.order_by(BarRow.ts)
        with self.Session() as s:
            rows = s.scalars(stmt).all()
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "spread"])
        df = pd.DataFrame(
            {"open": [r.open for r in rows], "high": [r.high for r in rows], "low": [r.low for r in rows],
             "close": [r.close for r in rows], "volume": [r.volume for r in rows], "spread": [r.spread for r in rows]},
            index=pd.DatetimeIndex([pd.Timestamp(r.ts) for r in rows], name="ts"),
        )
        df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
        df.attrs["source"] = rows[0].source
        return df

    def bar_inventory(self) -> list[dict]:
        stmt = select(BarRow.symbol, BarRow.timeframe, BarRow.source, func.count(), func.min(BarRow.ts), func.max(BarRow.ts)).group_by(
            BarRow.symbol, BarRow.timeframe, BarRow.source)
        with self.Session() as s:
            return [dict(symbol=a, timeframe=b, source=c, bars=d, start=e, end=f) for a, b, c, d, e, f in s.execute(stmt)]

    # ------------------------------------------------------------------ ticks
    def insert_ticks(self, symbol: str, df: pd.DataFrame, source: str) -> int:
        rows = []
        seq: dict[Any, int] = {}
        for ts, r in zip(df.index, df.itertuples(index=False)):
            k = ts
            seq[k] = seq.get(k, -1) + 1
            rows.append(dict(symbol=symbol, ts=ts.to_pydatetime(), seq=seq[k], bid=r.bid, ask=r.ask,
                             bid_volume=getattr(r, "bid_volume", None), ask_volume=getattr(r, "ask_volume", None), source=source))
        return self._upsert(TickRow, rows, ["symbol", "ts", "seq"])

    def load_ticks(self, symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
        stmt = select(TickRow).where(TickRow.symbol == symbol, TickRow.ts >= start, TickRow.ts < end).order_by(TickRow.ts, TickRow.seq)
        with self.Session() as s:
            rows = s.scalars(stmt).all()
        return pd.DataFrame(
            {"bid": [r.bid for r in rows], "ask": [r.ask for r in rows]},
            index=pd.DatetimeIndex([pd.Timestamp(r.ts) for r in rows], name="ts"),
        )

    # ------------------------------------------------------------------ quality / calendar
    def save_quality_report(self, symbol: str, timeframe: str, source: str, passed: bool, score: float, report: dict) -> None:
        with self.Session.begin() as s:
            s.add(DataQualityRow(ts=utcnow(), symbol=symbol, timeframe=timeframe, source=source, passed=bool(passed), score=float(score), report=jsonable(report)))

    def latest_quality_reports(self) -> list[dict]:
        with self.Session() as s:
            sub = select(DataQualityRow.symbol, func.max(DataQualityRow.id).label("mid")).group_by(DataQualityRow.symbol).subquery()
            rows = s.scalars(select(DataQualityRow).join(sub, DataQualityRow.id == sub.c.mid)).all()
            return [dict(symbol=r.symbol, timeframe=r.timeframe, source=r.source, passed=r.passed, score=r.score, ts=r.ts, report=r.report) for r in rows]

    def upsert_events(self, events: Iterable[dict]) -> int:
        return self._upsert(EconomicEventRow, list(events), ["event_id"])

    def load_events(self, start: datetime, end: datetime) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(EconomicEventRow).where(EconomicEventRow.ts >= start, EconomicEventRow.ts <= end).order_by(EconomicEventRow.ts)).all()
            return [dict(event_id=r.event_id, ts=r.ts, currency=r.currency, title=r.title, impact=r.impact,
                         forecast=r.forecast, previous=r.previous, actual=r.actual, source=r.source) for r in rows]

    # ------------------------------------------------------------------ signals
    def save_signal(self, sig: Signal) -> None:
        self._upsert(SignalRow, [dict(signal_id=sig.signal_id, ts=sig.ts, symbol=sig.symbol, direction=sig.direction.value,
                                      grade=sig.grade.value, strategy_id=sig.strategy_id, timeframe=sig.timeframe,
                                      payload=sig.model_dump(mode="json"))], ["signal_id"])

    def set_signal_outcome(self, signal_id: str, outcome: str, r: float | None) -> None:
        with self.Session.begin() as s:
            row = s.get(SignalRow, signal_id)
            if row:
                row.outcome, row.outcome_r = outcome, r

    def recent_signals(self, limit: int = 200, symbol: str | None = None) -> list[dict]:
        stmt = select(SignalRow).order_by(SignalRow.ts.desc()).limit(limit)
        if symbol:
            stmt = stmt.where(SignalRow.symbol == symbol)
        with self.Session() as s:
            return [dict(r.payload, outcome=r.outcome, outcome_r=r.outcome_r) for r in s.scalars(stmt).all()]

    # ------------------------------------------------------------------ execution
    def save_order(self, o: Order) -> None:
        self._upsert(OrderRow, [dict(order_id=o.order_id, client_order_id=o.client_order_id, created_at=o.created_at,
                                     updated_at=o.updated_at, mode=o.mode.value, symbol=o.symbol, strategy_id=o.strategy_id,
                                     side=o.side.value, units=o.units, status=o.status.value, payload=o.model_dump(mode="json"))],
                     ["order_id"])

    def order_by_client_id(self, client_order_id: str) -> dict | None:
        with self.Session() as s:
            r = s.scalars(select(OrderRow).where(OrderRow.client_order_id == client_order_id)).first()
            return r.payload if r else None

    def recent_orders(self, limit: int = 200) -> list[dict]:
        with self.Session() as s:
            return [r.payload for r in s.scalars(select(OrderRow).order_by(OrderRow.created_at.desc()).limit(limit)).all()]

    def save_fill(self, f: Fill) -> None:
        self._upsert(FillRow, [dict(fill_id=f.fill_id, order_id=f.order_id, ts=f.ts, symbol=f.symbol, side=f.side.value,
                                    units=f.units, price=f.price, reason=f.reason, slippage_pips=f.slippage_pips,
                                    commission=f.commission, spread_cost=f.spread_cost, strategy_id=f.strategy_id)], ["fill_id"])

    def recent_fills(self, limit: int = 500) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(FillRow).order_by(FillRow.ts.desc()).limit(limit)).all()
            return [dict(fill_id=r.fill_id, order_id=r.order_id, ts=r.ts, symbol=r.symbol, side=r.side, units=r.units, price=r.price,
                         reason=r.reason, slippage_pips=r.slippage_pips, commission=r.commission, spread_cost=r.spread_cost,
                         strategy_id=r.strategy_id) for r in rows]

    def save_trade(self, t: ClosedTrade) -> None:
        self._upsert(TradeRow, [dict(trade_id=t.trade_id, closed_at=t.closed_at, symbol=t.symbol, strategy_id=t.strategy_id,
                                     payload=t.model_dump(mode="json"), net_pnl=t.net_pnl)], ["trade_id"])

    def trades(self, start: datetime | None = None, end: datetime | None = None) -> list[ClosedTrade]:
        stmt = select(TradeRow).order_by(TradeRow.closed_at)
        if start:
            stmt = stmt.where(TradeRow.closed_at >= start)
        if end:
            stmt = stmt.where(TradeRow.closed_at <= end)
        with self.Session() as s:
            return [ClosedTrade.model_validate(r.payload) for r in s.scalars(stmt).all()]

    def save_equity(self, ts: datetime, balance: float, equity: float, open_positions: int, account: str = "sim") -> None:
        self._upsert(EquitySnapshotRow, [dict(ts=ts, account=account, balance=balance, equity=equity, open_positions=open_positions)], ["ts", "account"])

    def equity_curve(self, account: str = "sim") -> pd.Series:
        with self.Session() as s:
            rows = s.execute(select(EquitySnapshotRow.ts, EquitySnapshotRow.equity).where(EquitySnapshotRow.account == account).order_by(EquitySnapshotRow.ts)).all()
        if not rows:
            return pd.Series(dtype=float)
        idx = pd.DatetimeIndex([pd.Timestamp(r[0]) for r in rows])
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        return pd.Series([r[1] for r in rows], index=idx, name="equity")

    # ------------------------------------------------------------------ risk
    def save_risk_decision(self, d: RiskDecision) -> None:
        self._upsert(RiskDecisionRow, [dict(decision_id=d.decision_id, intent_id=d.intent_id, ts=d.ts, approved=d.approved,
                                            payload=d.model_dump(mode="json"))], ["decision_id"])

    def save_incident(self, incident: dict) -> None:
        self._upsert(RiskIncidentRow, [incident], ["incident_id"])

    def incidents(self, limit: int = 100) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(RiskIncidentRow).order_by(RiskIncidentRow.ts.desc()).limit(limit)).all()
            return [dict(incident_id=r.incident_id, ts=r.ts, severity=r.severity, limit_name=r.limit_name, value=r.value,
                         limit_value=r.limit_value, action=r.action, details=r.details, resolved=r.resolved) for r in rows]

    # ------------------------------------------------------------------ research
    def save_backtest_run(self, row: dict) -> None:
        self._upsert(BacktestRunRow, [row], ["run_id"])

    def backtest_runs(self, limit: int = 200) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(BacktestRunRow).order_by(BacktestRunRow.created_at.desc()).limit(limit)).all()
            return [{c.name: getattr(r, c.name) for c in BacktestRunRow.__table__.columns} for r in rows]

    def upsert_strategy_stats(self, rows: Sequence[dict]) -> int:
        return self._upsert(StrategyStatsRow, list(rows), ["strategy_id", "symbol", "timeframe"])

    def strategy_stats(self) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(StrategyStatsRow)).all()
            return [{c.name: getattr(r, c.name) for c in StrategyStatsRow.__table__.columns} for r in rows]

    # ------------------------------------------------------------------ system
    def log_system_event(self, component: str, level: str, message: str, details: dict | None = None) -> None:
        with self.Session.begin() as s:
            s.add(SystemEventRow(ts=utcnow(), component=component, level=level, message=message, details=jsonable(details or {})))

    def system_events(self, limit: int = 200) -> list[dict]:
        with self.Session() as s:
            rows = s.scalars(select(SystemEventRow).order_by(SystemEventRow.id.desc()).limit(limit)).all()
            return [dict(ts=r.ts, component=r.component, level=r.level, message=r.message, details=r.details) for r in rows]

    def purge_execution_state(self) -> None:
        """Test/demo helper: clears simulated trading state (never touches market data)."""
        with self.Session.begin() as s:
            for m in (OrderRow, FillRow, TradeRow, EquitySnapshotRow, RiskDecisionRow, RiskIncidentRow, SignalRow):
                s.execute(delete(m))
