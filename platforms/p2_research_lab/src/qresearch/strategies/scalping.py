"""Forex scalping strategies (intraday, M1/M5). REQUIRE intraday bars with measured spreads
(e.g. Dukascopy ticks -> M1). They are NOT meaningful on daily data and the lab refuses to
run them on D1/W1.

Scalping edges are small relative to costs; every rule includes a spread filter and the
backtests use measured spreads where available."""
from __future__ import annotations

import numpy as np
import pandas as pd

from qcore.indicators import atr, bollinger_z, ema, rsi
from qcore.instruments import REGISTRY
from qcore.models import OrderType, Side
from qcore.timeutil import resample_ohlc, session_labels

from ..engine_event import BarContext, EntryOrder, ExitOrder
from .base import EventStrategyBase, StrategySpec
from .breakout import EV_COSTS

INTRADAY = ["M1", "M5"]


def _spread_pips(df: pd.DataFrame, i: int, symbol: str) -> float:
    inst = REGISTRY.get(symbol)
    sp = df["spread"].iat[i] if "spread" in df else np.nan
    return inst.to_pips(sp) if sp == sp else inst.assumed_spread_pips


def _htf_trend(df: pd.DataFrame, tf: str, span: int) -> pd.Series:
    """Higher-timeframe EMA slope sign, aligned back to the base index WITHOUT look-ahead:
    a higher-TF bar is only known after it closes, so values are shifted by one HTF bar."""
    h = resample_ohlc(df[["open", "high", "low", "close"]], tf)
    slope = np.sign(ema(h["close"], span).diff()).shift(1)  # known only after the HTF bar closed
    return slope.reindex(df.index, method="ffill").fillna(0.0)


class LondonOpenBreakout(EventStrategyBase):
    strategy_id = "scalp_london_breakout"
    default_params = {"buffer_pips": 2.0, "max_range_pips": 40.0, "min_range_pips": 8.0, "tp_r": 1.5, "risk": 0.0025,
                      "max_spread_pips": 1.5, "window_bars": 120}
    param_grid = {"buffer_pips": [1.0, 2.0, 4.0], "tp_r": [1.0, 1.5, 2.0]}
    spec = StrategySpec(
        name="London-open Asian-range breakout", family="scalping",
        hypothesis="Liquidity arriving at the London open resolves the overnight (Asian) range; breaks of that range in "
                   "the first two London hours tend to extend at least 1R before reverting.",
        formulation="AR_d = [min L, max H] over the ASIA session of day d. During LONDON (first window_bars): buy-stop at "
                    "AR_hi + buffer, sell-stop at AR_lo - buffer; SL at the opposite side of the range; TP = R x risk; "
                    "flat by the end of the London session.",
        entry="Stop orders at range +/- buffer, only if min_range <= range <= max_range and spread <= max_spread.",
        exit="TP, SL, or forced exit when the London session ends.",
        stop_loss="Opposite side of the Asian range.",
        position_sizing="Fixed fractional (0.25% default).",
        cost_assumptions=EV_COSTS, data_requirements="M1/M5 bars with spreads, 24h coverage.", timeframes=INTRADAY,
    )

    def prepare(self, data):
        for s, df in data.items():
            lab = session_labels(df.index)
            df["session"] = lab.values
            day = df.index.normalize()
            asia = (lab == "ASIA").to_numpy()
            hi = df["high"].where(asia).groupby(day).cummax()
            lo = df["low"].where(asia).groupby(day).cummin()
            df["ar_hi"] = hi.groupby(day).ffill()
            df["ar_lo"] = lo.groupby(day).ffill()
            lon = df["session"].isin(["LONDON", "TOKYO_LONDON_OVERLAP"]).to_numpy()
            df["lon_bar"] = pd.Series(lon.astype(int), index=df.index).groupby(day).cumsum().where(lon, 0)
        return data

    def on_bar(self, ctx: BarContext):
        out = []
        i = ctx.i
        for s, df in ctx.data.items():
            inst = REGISTRY.get(s)
            sess = df["session"].iat[i]
            if ctx.has_position(s):
                if sess not in ("LONDON", "TOKYO_LONDON_OVERLAP", "LONDON_NY_OVERLAP"):
                    out.append(ExitOrder(s, "session_end"))
                continue
            k = df["lon_bar"].iat[i]
            if not (1 <= k <= self.window_bars):
                continue
            hi, lo = df["ar_hi"].iat[i], df["ar_lo"].iat[i]
            if not (hi == hi and lo == lo):
                continue
            rng = inst.to_pips(hi - lo)
            if not (self.min_range_pips <= rng <= self.max_range_pips) or _spread_pips(df, i, s) > self.max_spread_pips:
                continue
            b = inst.from_pips(self.buffer_pips)
            up, dn = hi + b, lo - b
            c = df["close"].iat[i]
            if lo < c < hi:
                out.append(EntryOrder(s, Side.BUY, lo, up + self.tp_r * (up - lo), OrderType.STOP, up, self.risk, tag="lon_bo_up"))
                out.append(EntryOrder(s, Side.SELL, hi, dn - self.tp_r * (hi - dn), OrderType.STOP, dn, self.risk, tag="lon_bo_dn"))
        return out


class BollingerScalpReversion(EventStrategyBase):
    strategy_id = "scalp_bollinger_reversion"
    default_params = {"n": 20, "entry_z": 2.5, "rsi_n": 7, "rsi_lo": 20, "rsi_hi": 80, "sl_atr": 1.5, "risk": 0.0025,
                      "max_spread_pips": 1.2, "max_bars": 30, "htf": "M15", "htf_span": 20}
    param_grid = {"entry_z": [2.0, 2.5, 3.0], "sl_atr": [1.0, 1.5, 2.0]}
    spec = StrategySpec(
        name="M1 Bollinger/RSI exhaustion reversion", family="scalping",
        hypothesis="Short-lived liquidity sweeps beyond 2.5 sigma on M1, when the M15 trend is flat, are followed by partial "
                   "reversion to the mean; the edge exists only with tight spreads.",
        formulation="z = (C - SMA_n)/sd_n; long if z < -z_in and RSI_7 < rsi_lo and M15 EMA slope <= 0 is not strongly down "
                    "(slope == 0 or opposite) ; TP = SMA_n at signal time; SL = sl_atr x ATR; time exit after max_bars.",
        entry="Exhaustion extreme + RSI confirmation + spread filter + non-trending higher timeframe.",
        exit="TP at the moving average, SL, or time exit.",
        stop_loss="sl_atr x ATR(14).",
        position_sizing="Fixed fractional 0.25%.",
        cost_assumptions=EV_COSTS, data_requirements="M1 bars with measured spread.", timeframes=INTRADAY,
    )

    def prepare(self, data):
        for df in data.values():
            df["atr"] = atr(df, 14)
            df["z"] = bollinger_z(df["close"], self.n)
            df["ma"] = df["close"].rolling(self.n).mean()
            df["rsi"] = rsi(df["close"], self.rsi_n)
            df["htf"] = _htf_trend(df, self.htf, self.htf_span)
        return data

    def on_bar(self, ctx: BarContext):
        out = []
        i = ctx.i
        for s, df in ctx.data.items():
            if ctx.has_position(s) or _spread_pips(df, i, s) > self.max_spread_pips:
                continue
            z, r, a, ma, h = df["z"].iat[i], df["rsi"].iat[i], df["atr"].iat[i], df["ma"].iat[i], df["htf"].iat[i]
            if not (z == z and a == a):
                continue
            c = df["close"].iat[i]
            if z < -self.entry_z and r < self.rsi_lo and h >= 0:
                out.append(EntryOrder(s, Side.BUY, c - self.sl_atr * a, ma, risk_fraction=self.risk, max_bars=self.max_bars, tag="bb_long"))
            elif z > self.entry_z and r > self.rsi_hi and h <= 0:
                out.append(EntryOrder(s, Side.SELL, c + self.sl_atr * a, ma, risk_fraction=self.risk, max_bars=self.max_bars, tag="bb_short"))
        return out


class MomentumBurstScalp(EventStrategyBase):
    strategy_id = "scalp_momentum_burst"
    default_params = {"roc_bars": 5, "burst_atr": 1.5, "sl_atr": 1.0, "trail_atr": 1.0, "risk": 0.0025, "max_spread_pips": 1.2,
                      "max_bars": 45, "htf": "H1", "htf_span": 20, "sessions": ("LONDON", "LONDON_NY_OVERLAP", "NEW_YORK")}
    param_grid = {"burst_atr": [1.0, 1.5, 2.0], "trail_atr": [0.75, 1.0, 1.5]}
    spec = StrategySpec(
        name="Momentum burst with higher-timeframe alignment", family="scalping",
        hypothesis="Sharp M1 impulses aligned with the H1 trend during liquid sessions reflect informed flow and continue "
                   "briefly; a trailing stop harvests the continuation.",
        formulation="ROC = C_t - C_{t-k}; long if ROC > burst x ATR and H1 slope > 0 and session liquid and spread ok; "
                    "SL = sl x ATR; trailing stop trail x ATR (in pips); time exit max_bars.",
        entry="Impulse beyond burst x ATR in the H1 trend direction.",
        exit="Trailing stop or time exit.",
        stop_loss="Initial sl_atr x ATR, then trailing.",
        position_sizing="Fixed fractional 0.25%.",
        cost_assumptions=EV_COSTS, data_requirements="M1 bars with spread.", timeframes=INTRADAY,
    )

    def prepare(self, data):
        for s, df in data.items():
            df["atr"] = atr(df, 14)
            df["roc"] = df["close"] - df["close"].shift(self.roc_bars)
            df["htf"] = _htf_trend(df, self.htf, self.htf_span)
            df["session"] = session_labels(df.index).values
        return data

    def on_bar(self, ctx: BarContext):
        out = []
        i = ctx.i
        for s, df in ctx.data.items():
            if ctx.has_position(s) or df["session"].iat[i] not in self.sessions or _spread_pips(df, i, s) > self.max_spread_pips:
                continue
            a, roc, h = df["atr"].iat[i], df["roc"].iat[i], df["htf"].iat[i]
            if not (a == a and roc == roc):
                continue
            inst = REGISTRY.get(s)
            c = df["close"].iat[i]
            trail = inst.to_pips(self.trail_atr * a)
            if roc > self.burst_atr * a and h > 0:
                out.append(EntryOrder(s, Side.BUY, c - self.sl_atr * a, None, risk_fraction=self.risk, trailing_stop_pips=trail, max_bars=self.max_bars, tag="burst_up"))
            elif roc < -self.burst_atr * a and h < 0:
                out.append(EntryOrder(s, Side.SELL, c + self.sl_atr * a, None, risk_fraction=self.risk, trailing_stop_pips=trail, max_bars=self.max_bars, tag="burst_dn"))
        return out
