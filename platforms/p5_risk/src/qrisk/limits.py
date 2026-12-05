"""Configurable risk limits (config/risk_limits.yaml). Hashable so live authorisation can pin
the exact limits a human signed off on."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class StrategyLimits(BaseModel):
    max_consecutive_losses: int = 6
    max_strategy_drawdown_pct: float = 5.0
    risk_allocation_pct: float | None = None  # share of total risk budget (None = equal)


class RiskLimits(BaseModel):
    # trade level
    max_risk_per_trade_pct: float = 0.5  # loss at stop, % of equity
    require_stop_loss: bool = True
    min_reward_risk: float = 1.0
    max_position_notional_x_equity: float = 5.0
    max_units_per_order: float = 2_000_000
    # portfolio level
    max_open_positions: int = 4
    max_gross_exposure_x_equity: float = 10.0
    max_currency_exposure_x_equity: float = 6.0
    max_correlated_positions: int = 2  # same-direction positions with |corr| >= threshold
    correlation_threshold: float = 0.7
    # loss limits
    max_daily_loss_pct: float = 2.0
    max_drawdown_pct: float = 8.0
    max_var_99_pct: float = 3.0  # 1-day 99% historical VaR, % of equity
    # market conditions
    max_spread_pips: dict[str, float] = Field(default_factory=lambda: {"EURUSD": 1.5, "GBPUSD": 2.0, "USDJPY": 1.8, "AUDUSD": 1.8,
                                                                        "USDCAD": 2.5, "EURJPY": 2.5, "GBPJPY": 3.5})
    default_max_spread_pips: float = 3.0
    # breach behaviour
    liquidation_policy: str = "hold"  # hold | flatten
    liquidation_policy_tested: bool = False  # 'flatten' is only honoured when this is True
    strategy: StrategyLimits = Field(default_factory=StrategyLimits)

    @classmethod
    def load(cls, path: str | Path | None) -> "RiskLimits":
        if path and Path(path).exists():
            return cls.model_validate(yaml.safe_load(Path(path).read_text()) or {})
        return cls()

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.model_dump(), sort_keys=True).encode()).hexdigest()

    def spread_cap(self, symbol: str) -> float:
        return self.max_spread_pips.get(symbol, self.default_max_spread_pips)
