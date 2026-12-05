"""Unified database schema for the whole ecosystem (SQLAlchemy 2.0).

Works on PostgreSQL/TimescaleDB (production) and SQLite (tests / single-user laptop).
On TimescaleDB, `bars`, `ticks` and `quotes_spread` become hypertables (see
qcore.db.engine.init_db and deploy/sql/timescale.sql).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


TS = DateTime(timezone=True)


# ------------------------------------------------------------------ P1 market data
class InstrumentRow(Base):
    __tablename__ = "instruments"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    base: Mapped[str] = mapped_column(String(8))
    quote: Mapped[str] = mapped_column(String(8))
    pip_size: Mapped[float] = mapped_column(Float)
    price_precision: Mapped[int] = mapped_column(Integer)
    asset_class: Mapped[str] = mapped_column(String(16), default="FX")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class BarRow(Base):
    __tablename__ = "bars"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(4), primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS, primary_key=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    spread: Mapped[float | None] = mapped_column(Float, nullable=True)  # mean spread (price units)
    source: Mapped[str] = mapped_column(String(32), default="unknown")
    price_type: Mapped[str] = mapped_column(String(8), default="mid")  # mid | bid | ask


class TickRow(Base):
    __tablename__ = "ticks"
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, default=0)
    bid: Mapped[float] = mapped_column(Float)
    ask: Mapped[float] = mapped_column(Float)
    bid_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask_volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="unknown")


class DataQualityRow(Base):
    __tablename__ = "data_quality_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(TS)
    symbol: Mapped[str] = mapped_column(String(16))
    timeframe: Mapped[str] = mapped_column(String(4))
    source: Mapped[str] = mapped_column(String(32))
    passed: Mapped[bool] = mapped_column(Boolean)
    score: Mapped[float] = mapped_column(Float)
    report: Mapped[dict] = mapped_column(JSON)


class EconomicEventRow(Base):
    __tablename__ = "economic_events"
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    currency: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(256))
    impact: Mapped[str] = mapped_column(String(16))  # HIGH | MEDIUM | LOW | HOLIDAY
    forecast: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(32))


# ------------------------------------------------------------------ P2 research
class BacktestRunRow(Base):
    __tablename__ = "backtest_runs"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(TS)
    strategy_id: Mapped[str] = mapped_column(String(64), index=True)
    params: Mapped[dict] = mapped_column(JSON)
    symbols: Mapped[list] = mapped_column(JSON)
    timeframe: Mapped[str] = mapped_column(String(4))
    data_source: Mapped[str] = mapped_column(String(64))
    data_hash: Mapped[str] = mapped_column(String(64))
    cost_model: Mapped[dict] = mapped_column(JSON)
    in_sample: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    out_of_sample: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    walk_forward: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    robustness: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    decision: Mapped[str] = mapped_column(String(32))
    decision_reasons: Mapped[list] = mapped_column(JSON)


class StrategyStatsRow(Base):
    """Validated out-of-sample statistics per signal engine; feeds the signal ranking."""

    __tablename__ = "strategy_stats"
    strategy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(4), primary_key=True)
    updated_at: Mapped[datetime] = mapped_column(TS)
    n_trades: Mapped[int] = mapped_column(Integer)
    win_rate: Mapped[float] = mapped_column(Float)
    win_rate_ci_low: Mapped[float] = mapped_column(Float)
    expectancy_r: Mapped[float] = mapped_column(Float)
    profit_factor: Mapped[float | None] = mapped_column(Float, nullable=True)
    sharpe_oos: Mapped[float | None] = mapped_column(Float, nullable=True)
    validated: Mapped[bool] = mapped_column(Boolean, default=False)
    by_regime: Mapped[dict] = mapped_column(JSON, default=dict)


# ------------------------------------------------------------------ P3 signals
class SignalRow(Base):
    __tablename__ = "signals"
    signal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    grade: Mapped[str] = mapped_column(String(12))
    strategy_id: Mapped[str] = mapped_column(String(64))
    timeframe: Mapped[str] = mapped_column(String(4))
    payload: Mapped[dict] = mapped_column(JSON)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)  # TP | SL | EXPIRED | OPEN
    outcome_r: Mapped[float | None] = mapped_column(Float, nullable=True)


# ------------------------------------------------------------------ P4 execution
class OrderRow(Base):
    __tablename__ = "orders"
    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(TS, index=True)
    updated_at: Mapped[datetime] = mapped_column(TS)
    mode: Mapped[str] = mapped_column(String(12))
    symbol: Mapped[str] = mapped_column(String(16))
    strategy_id: Mapped[str] = mapped_column(String(64))
    side: Mapped[str] = mapped_column(String(4))
    units: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(12))
    payload: Mapped[dict] = mapped_column(JSON)


class FillRow(Base):
    __tablename__ = "fills"
    fill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(4))
    units: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(24))
    slippage_pips: Mapped[float] = mapped_column(Float)
    commission: Mapped[float] = mapped_column(Float)
    spread_cost: Mapped[float] = mapped_column(Float)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TradeRow(Base):
    __tablename__ = "trades"
    trade_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    closed_at: Mapped[datetime] = mapped_column(TS, index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    strategy_id: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    net_pnl: Mapped[float] = mapped_column(Float)


class EquitySnapshotRow(Base):
    __tablename__ = "equity_snapshots"
    ts: Mapped[datetime] = mapped_column(TS, primary_key=True)
    account: Mapped[str] = mapped_column(String(32), primary_key=True, default="sim")
    balance: Mapped[float] = mapped_column(Float)
    equity: Mapped[float] = mapped_column(Float)
    open_positions: Mapped[int] = mapped_column(Integer)


# ------------------------------------------------------------------ P5 risk
class RiskIncidentRow(Base):
    __tablename__ = "risk_incidents"
    incident_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    severity: Mapped[str] = mapped_column(String(12))
    limit_name: Mapped[str] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    limit_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(JSON)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class RiskDecisionRow(Base):
    __tablename__ = "risk_decisions"
    decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    intent_id: Mapped[str] = mapped_column(String(64), index=True)
    ts: Mapped[datetime] = mapped_column(TS)
    approved: Mapped[bool] = mapped_column(Boolean)
    payload: Mapped[dict] = mapped_column(JSON)


# ------------------------------------------------------------------ audit
class AuditRow(Base):
    """Append-only, hash-chained log of every decision. Tampering breaks the chain."""

    __tablename__ = "audit_log"
    seq: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    event_type: Mapped[str] = mapped_column(String(48), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class SystemEventRow(Base):
    __tablename__ = "system_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(TS, index=True)
    component: Mapped[str] = mapped_column(String(48))
    level: Mapped[str] = mapped_column(String(12))
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSON, default=dict)


Index("ix_bars_symbol_tf_ts", BarRow.symbol, BarRow.timeframe, BarRow.ts)

HYPERTABLES = {"bars": "ts", "ticks": "ts", "equity_snapshots": "ts"}
