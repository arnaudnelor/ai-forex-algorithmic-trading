"""Strategy templates.

Two kinds:
  PortfolioStrategy -> target_weights(data) (fast engine; WFA/PBO/optimisation friendly)
  EventStrategy     -> on_bar(ctx) with explicit stops/targets (scalping, breakouts)

Every strategy MUST carry a StrategySpec: the hypothesis and rules are part of the code,
so research reports are generated from the same source the backtest runs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from qcore.indicators import realized_vol
from qcore.timeutil import BARS_PER_YEAR

from ..engine_event import EventStrategy


@dataclass
class StrategySpec:
    name: str
    family: str
    hypothesis: str
    formulation: str
    entry: str
    exit: str
    stop_loss: str
    position_sizing: str
    cost_assumptions: str
    data_requirements: str
    timeframes: list[str] = field(default_factory=lambda: ["D1"])
    references: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class ParamMixin:
    default_params: ClassVar[dict[str, Any]] = {}
    param_grid: ClassVar[dict[str, list]] = {}

    def __init__(self, **params: Any) -> None:
        unknown = set(params) - set(self.default_params)
        if unknown:
            raise ValueError(f"unknown params for {type(self).__name__}: {unknown}")
        self.params = {**self.default_params, **params}

    def __getattr__(self, item: str) -> Any:
        params = self.__dict__.get("params", {})
        if item in params:
            return params[item]
        raise AttributeError(item)


class PortfolioStrategy(ParamMixin):
    strategy_id: ClassVar[str] = "base"
    kind: ClassVar[str] = "portfolio"
    spec: ClassVar[StrategySpec]
    min_symbols: ClassVar[int] = 1
    timeframe: str = "D1"

    def target_weights(self, data: dict[str, pd.DataFrame]) -> pd.DataFrame:  # pragma: no cover - interface
        raise NotImplementedError


class EventStrategyBase(ParamMixin, EventStrategy):
    kind: ClassVar[str] = "event"
    spec: ClassVar[StrategySpec]
    min_symbols: ClassVar[int] = 1

    def __init__(self, timeframe: str = "M1", **params: Any) -> None:
        ParamMixin.__init__(self, **params)
        self.timeframe = timeframe


# ------------------------------------------------------------------ shared sizing helpers
def vol_target_scale(close: pd.Series, timeframe: str, target_vol: float, lookback: int = 20, cap: float = 3.0) -> pd.Series:
    """Leverage that targets `target_vol` annualised volatility for one instrument (causal)."""
    rv = realized_vol(close, lookback, BARS_PER_YEAR[timeframe])
    return (target_vol / rv).clip(upper=cap).fillna(0.0)


def combine(weights: dict[str, pd.Series]) -> pd.DataFrame:
    return pd.DataFrame(weights).fillna(0.0)


def sign(s: pd.Series) -> pd.Series:
    return pd.Series(np.sign(s.to_numpy()), index=s.index).fillna(0.0)
