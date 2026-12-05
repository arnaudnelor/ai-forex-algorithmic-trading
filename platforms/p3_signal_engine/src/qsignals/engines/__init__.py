"""Independent signal engines. Each returns at most one Candidate per bar and never looks
beyond row i of the causally-aligned feature frame."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from qcore.models import Direction, Regime


@dataclass
class Candidate:
    engine_id: str
    direction: Direction
    entry: float
    stop_loss: float
    take_profit: float
    strength: float  # engine-specific 0..1
    preferred_regimes: tuple[str, ...]
    rationale: list[str] = field(default_factory=list)

    @property
    def risk_reward(self) -> float:
        risk = abs(self.entry - self.stop_loss)
        return abs(self.take_profit - self.entry) / risk if risk > 0 else 0.0


class SignalEngineBase:
    engine_id = "base"
    preferred_regimes: tuple[str, ...] = ()

    def __init__(self, tp_r: float = 2.0, sl_atr: float = 1.5) -> None:
        self.tp_r, self.sl_atr = tp_r, sl_atr

    def evaluate(self, F: pd.DataFrame, i: int, htfs: list[str]) -> Candidate | None:  # pragma: no cover - interface
        raise NotImplementedError

    @staticmethod
    def htf_slopes(F: pd.DataFrame, i: int, htfs: list[str]) -> list[float]:
        return [F[f"{tf}_slope"].iat[i] for tf in htfs if f"{tf}_slope" in F and F[f"{tf}_slope"].iat[i] == F[f"{tf}_slope"].iat[i]]

    def _bracket(self, d: Direction, entry: float, a: float, stop_hint: float | None = None) -> tuple[float, float]:
        sl = entry - self.sl_atr * a if d is Direction.BUY else entry + self.sl_atr * a
        if stop_hint is not None and stop_hint == stop_hint:
            # use structure stop if it is between 0.75 and 3 ATR away (beyond it by 0.2 ATR)
            hint = stop_hint - 0.2 * a if d is Direction.BUY else stop_hint + 0.2 * a
            dist = abs(entry - hint)
            if 0.75 * a <= dist <= 3 * a and ((d is Direction.BUY and hint < entry) or (d is Direction.SELL and hint > entry)):
                sl = hint
        risk = abs(entry - sl)
        tp = entry + self.tp_r * risk if d is Direction.BUY else entry - self.tp_r * risk
        return sl, tp


class TrendPullbackEngine(SignalEngineBase):
    """Trend continuation after a pullback to the EMA20 with HTF agreement."""

    engine_id = "eng_trend_pullback"
    preferred_regimes = (Regime.TRENDING_UP.value, Regime.TRENDING_DOWN.value)

    def evaluate(self, F, i, htfs):
        r = F.iloc[i]
        a = r["atr"]
        if not (a == a and r["ema50"] == r["ema50"]):
            return None
        slopes = self.htf_slopes(F, i, htfs)
        near = abs(r["close"] - r["ema20"]) <= 0.5 * a
        if r["slope"] > 0 and r["close"] > r["ema50"] and near and r["rsi"] > 45 and all(s >= 0 for s in slopes) and r["structure"] >= 0:
            d = Direction.BUY
            sl, tp = self._bracket(d, r["close"], a, r["last_swing_low"])
        elif r["slope"] < 0 and r["close"] < r["ema50"] and near and r["rsi"] < 55 and all(s <= 0 for s in slopes) and r["structure"] <= 0:
            d = Direction.SELL
            sl, tp = self._bracket(d, r["close"], a, r["last_swing_high"])
        else:
            return None
        strength = float(np.clip((r["er"] if r["er"] == r["er"] else 0) / 0.5, 0, 1))
        return Candidate(self.engine_id, d, r["close"], sl, tp, strength, self.preferred_regimes,
                         [f"EMA50 slope {'up' if d is Direction.BUY else 'down'}, price pulled back to EMA20 (within 0.5 ATR)",
                          f"higher timeframes agree ({len(slopes)} checked)", f"market structure {r['structure']:+.1f}"])


class BreakoutEngine(SignalEngineBase):
    """Close beyond the prior 20-bar channel with expanding volatility."""

    engine_id = "eng_breakout"
    preferred_regimes = (Regime.TRENDING_UP.value, Regime.TRENDING_DOWN.value, Regime.VOLATILE.value)

    def evaluate(self, F, i, htfs):
        if i < 5:
            return None
        r = F.iloc[i]
        a = r["atr"]
        if not (a == a and r["hi20"] == r["hi20"]):
            return None
        expanding = F["atr"].iat[i] > F["atr"].iat[i - 5]
        slopes = self.htf_slopes(F, i, htfs)
        if r["close"] > r["hi20"] and expanding and not any(s < 0 for s in slopes):
            d, dist = Direction.BUY, (r["close"] - r["hi20"]) / a
        elif r["close"] < r["lo20"] and expanding and not any(s > 0 for s in slopes):
            d, dist = Direction.SELL, (r["lo20"] - r["close"]) / a
        else:
            return None
        sl, tp = self._bracket(d, r["close"], a)
        return Candidate(self.engine_id, d, r["close"], sl, tp, float(np.clip(dist, 0, 1)), self.preferred_regimes,
                         [f"close broke the 20-bar {'high' if d is Direction.BUY else 'low'} by {dist:.2f} ATR", "ATR expanding vs 5 bars ago",
                          "no higher timeframe opposes"])


class MeanReversionEngine(SignalEngineBase):
    """Fade 2-sigma extremes in ranging/quiet regimes when higher timeframes are not trending."""

    engine_id = "eng_mean_reversion"
    preferred_regimes = (Regime.RANGING.value, Regime.QUIET.value)

    def __init__(self, tp_r: float = 1.5, sl_atr: float = 1.5, z: float = 2.0) -> None:
        super().__init__(tp_r, sl_atr)
        self.z = z

    def evaluate(self, F, i, htfs):
        r = F.iloc[i]
        a = r["atr"]
        if not (a == a and r["bbz"] == r["bbz"]) or r["regime"] not in self.preferred_regimes:
            return None
        htf_trending = any(str(F[f"{tf}_regime"].iat[i]).startswith("TRENDING") for tf in htfs if f"{tf}_regime" in F)
        if htf_trending:
            return None
        if r["bbz"] < -self.z and r["rsi"] < 35:
            d = Direction.BUY
        elif r["bbz"] > self.z and r["rsi"] > 65:
            d = Direction.SELL
        else:
            return None
        sl, tp = self._bracket(d, r["close"], a)
        return Candidate(self.engine_id, d, r["close"], sl, tp, float(np.clip((abs(r["bbz"]) - self.z) / 1.0, 0, 1)), self.preferred_regimes,
                         [f"Bollinger z = {r['bbz']:.2f}, RSI {r['rsi']:.0f}", f"regime {r['regime']} and higher timeframes not trending"])


class MomentumEngine(SignalEngineBase):
    """Strong 10-bar impulse with ADX > 20 and every timeframe aligned."""

    engine_id = "eng_momentum"
    preferred_regimes = (Regime.TRENDING_UP.value, Regime.TRENDING_DOWN.value)

    def __init__(self, tp_r: float = 2.0, sl_atr: float = 1.5, k: float = 1.5) -> None:
        super().__init__(tp_r, sl_atr)
        self.k = k

    def evaluate(self, F, i, htfs):
        r = F.iloc[i]
        a = r["atr"]
        if not (a == a and r["roc10"] == r["roc10"] and r["adx"] == r["adx"]) or r["adx"] < 20:
            return None
        slopes = self.htf_slopes(F, i, htfs)
        if r["roc10"] > self.k * a and r["slope"] > 0 and slopes and all(s > 0 for s in slopes):
            d = Direction.BUY
        elif r["roc10"] < -self.k * a and r["slope"] < 0 and slopes and all(s < 0 for s in slopes):
            d = Direction.SELL
        else:
            return None
        sl, tp = self._bracket(d, r["close"], a)
        return Candidate(self.engine_id, d, r["close"], sl, tp, float(np.clip(abs(r["roc10"]) / a / (2 * self.k), 0, 1)), self.preferred_regimes,
                         [f"10-bar move {r['roc10'] / a:+.2f} ATR, ADX {r['adx']:.0f}", "all timeframes aligned"])


DEFAULT_ENGINES = [TrendPullbackEngine(), BreakoutEngine(), MeanReversionEngine(), MomentumEngine()]
