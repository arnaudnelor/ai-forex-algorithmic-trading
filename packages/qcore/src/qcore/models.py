"""Shared domain models (the ecosystem's common language).

Flow:  Quote/Bar -> Signal -> OrderIntent -> RiskDecision -> Order -> Fill -> Position
Every object is JSON-serialisable so it can travel over the event bus, the REST API and
into the audit trail unchanged.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, computed_field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def sign(self) -> int:
        return 1 if self is Side.BUY else -1


class Direction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"


class SignalGrade(str, Enum):
    STRONG = "STRONG"
    MODERATE = "MODERATE"
    WEAK = "WEAK"
    INVALID = "INVALID"
    NO_TRADE = "NO_TRADE"


class Regime(str, Enum):
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    RANGING = "RANGING"
    VOLATILE = "VOLATILE"
    QUIET = "QUIET"
    UNKNOWN = "UNKNOWN"


class TradingMode(str, Enum):
    SIMULATION = "SIMULATION"  # historical replay
    PAPER = "PAPER"  # live quotes, simulated fills (or broker practice account)
    LIVE = "LIVE"  # real money - disabled by default, guarded


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class OrderStatus(str, Enum):
    NEW = "NEW"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class Quote(BaseModel):
    symbol: str
    ts: datetime
    bid: float
    ask: float
    source: str = "unknown"

    @computed_field  # type: ignore[misc]
    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @computed_field  # type: ignore[misc]
    @property
    def spread(self) -> float:
        return self.ask - self.bid


class Signal(BaseModel):
    signal_id: str = Field(default_factory=lambda: new_id("sig"))
    symbol: str
    direction: Direction
    grade: SignalGrade
    strategy_id: str
    timeframe: str
    ts: datetime
    expires_at: datetime
    entry: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward: float | None = None
    # Heuristic 0-100 score built from rule agreement. It is NOT a probability.
    confidence_score: float = 0.0
    # Out-of-sample statistics of this engine, when validated (None = unvalidated).
    empirical_win_rate: float | None = None
    empirical_win_rate_ci_low: float | None = None
    empirical_expectancy_r: float | None = None
    empirical_sample_size: int | None = None
    regime: Regime = Regime.UNKNOWN
    volatility: dict[str, float] = Field(default_factory=dict)
    spread_pips: float | None = None
    spread_ok: bool | None = None
    session: str | None = None
    explanation: str = ""
    justification: dict[str, Any] = Field(default_factory=dict)
    no_trade_reasons: list[str] = Field(default_factory=list)
    rank: int | None = None

    @property
    def is_actionable(self) -> bool:
        return self.direction != Direction.WAIT and self.grade in (SignalGrade.STRONG, SignalGrade.MODERATE)


class OrderIntent(BaseModel):
    """What a strategy/operator WANTS to do. Cannot reach a broker without a RiskDecision."""

    intent_id: str = Field(default_factory=lambda: new_id("int"))
    signal_id: str | None = None
    strategy_id: str
    symbol: str
    side: Side
    units: float
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    reference_price: float | None = None  # price used for risk sizing
    stop_loss: float | None = None
    take_profit: float | None = None
    trailing_stop_pips: float | None = None
    reduce_only: bool = False
    ts: datetime = Field(default_factory=utcnow)

    def content_hash(self) -> str:
        payload = self.model_dump(mode="json", exclude={"ts"})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class RiskCheck(BaseModel):
    name: str
    passed: bool
    value: float | str | None = None
    limit: float | str | None = None
    message: str = ""


class RiskDecision(BaseModel):
    decision_id: str = Field(default_factory=lambda: new_id("rd"))
    intent_id: str
    intent_hash: str
    approved: bool
    approved_units: float = 0.0
    checks: list[RiskCheck] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    ts: datetime = Field(default_factory=utcnow)
    signature: str = ""  # HMAC by the risk engine; verified by the OMS


class Order(BaseModel):
    order_id: str = Field(default_factory=lambda: new_id("ord"))
    client_order_id: str
    intent_id: str
    decision_id: str
    strategy_id: str
    symbol: str
    side: Side
    units: float
    order_type: OrderType = OrderType.MARKET
    limit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    trailing_stop_pips: float | None = None
    status: OrderStatus = OrderStatus.NEW
    broker_order_id: str | None = None
    filled_units: float = 0.0
    avg_fill_price: float | None = None
    reject_reason: str | None = None
    mode: TradingMode = TradingMode.SIMULATION
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Fill(BaseModel):
    fill_id: str = Field(default_factory=lambda: new_id("fill"))
    order_id: str | None
    symbol: str
    side: Side
    units: float
    price: float
    ts: datetime
    reason: str = "entry"  # entry | stop_loss | take_profit | trailing_stop | manual | emergency
    expected_price: float | None = None
    slippage_pips: float = 0.0
    spread_cost: float = 0.0  # account currency
    commission: float = 0.0  # account currency
    strategy_id: str | None = None


class Position(BaseModel):
    position_id: str = Field(default_factory=lambda: new_id("pos"))
    symbol: str
    strategy_id: str
    units: float  # signed: + long, - short
    avg_price: float
    stop_loss: float | None = None
    take_profit: float | None = None
    trailing_stop_pips: float | None = None
    opened_at: datetime
    entry_order_id: str | None = None
    unrealized_pnl: float = 0.0
    initial_risk: float | None = None  # account ccy at entry (for R multiples)

    @property
    def side(self) -> Side:
        return Side.BUY if self.units > 0 else Side.SELL


class ClosedTrade(BaseModel):
    trade_id: str = Field(default_factory=lambda: new_id("trd"))
    symbol: str
    strategy_id: str
    side: Side
    units: float
    entry_price: float
    exit_price: float
    opened_at: datetime
    closed_at: datetime
    exit_reason: str
    gross_pnl: float
    costs: float
    net_pnl: float
    r_multiple: float | None = None
