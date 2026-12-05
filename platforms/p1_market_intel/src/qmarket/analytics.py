"""Market intelligence analytics: volatility, currency strength, correlation, sessions,
regime detection, derived crosses. All functions are causal and take mid-price bars."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from qcore.indicators import adx, atr, efficiency_ratio, ema, realized_vol, rolling_percentile, variance_ratio
from qcore.instruments import REGISTRY
from qcore.models import Regime
from qcore.timeutil import BARS_PER_YEAR, session_labels


# ------------------------------------------------------------------ volatility
def volatility_profile(df: pd.DataFrame, symbol: str, timeframe: str, atr_n: int = 14, pct_window: int = 250) -> dict:
    inst = REGISTRY.get(symbol)
    a = atr(df, atr_n)
    rv = realized_vol(df["close"], 20, BARS_PER_YEAR[timeframe])
    pct = rolling_percentile(a, pct_window)
    last = df.index[-1]
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "ts": str(last),
        "atr": float(a.iloc[-1]),
        "atr_pips": float(inst.to_pips(a.iloc[-1])),
        "realized_vol_annual": float(rv.iloc[-1]) if pd.notna(rv.iloc[-1]) else None,
        "atr_percentile": float(pct.iloc[-1]) if pd.notna(pct.iloc[-1]) else None,
        "range_pips_last": float(inst.to_pips(df["high"].iloc[-1] - df["low"].iloc[-1])),
    }


# ------------------------------------------------------------------ currency strength
def currency_strength(closes: dict[str, pd.Series], lookback: int = 20) -> pd.DataFrame:
    """Per-currency strength = mean of signed log returns of every pair containing it
    (+ when base, - when quote), over `lookback` bars, expressed in % and z-scored
    across currencies. Returns a time series (rows) x currencies (cols) of strength %."""
    rets = {s: np.log(c).diff(lookback) for s, c in closes.items()}
    df = pd.DataFrame(rets).dropna(how="all")
    ccys = sorted({REGISTRY.get(s).base for s in closes} | {REGISTRY.get(s).quote for s in closes})
    out = {}
    for c in ccys:
        parts = []
        for s in df.columns:
            inst = REGISTRY.get(s)
            if inst.base == c:
                parts.append(df[s])
            elif inst.quote == c:
                parts.append(-df[s])
        out[c] = pd.concat(parts, axis=1).mean(axis=1) * 100 if parts else np.nan
    return pd.DataFrame(out)


def strength_snapshot(closes: dict[str, pd.Series], lookback: int = 20) -> list[dict]:
    st = currency_strength(closes, lookback).dropna(how="all")
    if st.empty:
        return []
    last = st.iloc[-1].dropna()
    z = (last - last.mean()) / (last.std(ddof=0) or 1)
    return [{"currency": c, "strength_pct": round(float(last[c]), 4), "z": round(float(z[c]), 3)} for c in last.sort_values(ascending=False).index]


# ------------------------------------------------------------------ correlation
def correlation_matrix(closes: dict[str, pd.Series], window: int | None = 60) -> pd.DataFrame:
    rets = pd.DataFrame({s: np.log(c).diff() for s, c in closes.items()}).dropna()
    if window:
        rets = rets.iloc[-window:]
    return rets.corr()


def rolling_correlation(a: pd.Series, b: pd.Series, window: int = 60) -> pd.Series:
    ra, rb = np.log(a).diff(), np.log(b).diff()
    return ra.rolling(window).corr(rb)


# ------------------------------------------------------------------ sessions
def session_statistics(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Average range, absolute move and spread per session (intraday data only)."""
    inst = REGISTRY.get(symbol)
    lab = session_labels(df.index)
    tmp = pd.DataFrame({
        "session": lab.values,
        "range_pips": inst.to_pips(df["high"] - df["low"]).values,
        "abs_move_pips": inst.to_pips((df["close"] - df["open"]).abs()).values,
        "spread_pips": inst.to_pips(df["spread"]).values if "spread" in df else np.nan,
    })
    g = tmp.groupby("session")
    out = g.agg(bars=("range_pips", "size"), mean_range_pips=("range_pips", "mean"),
                mean_abs_move_pips=("abs_move_pips", "mean"), mean_spread_pips=("spread_pips", "mean"))
    out["range_to_spread"] = out["mean_range_pips"] / out["mean_spread_pips"]
    return out.sort_values("mean_range_pips", ascending=False)


# ------------------------------------------------------------------ regime
@dataclass
class RegimeState:
    regime: Regime
    efficiency_ratio: float | None
    adx: float | None
    atr_percentile: float | None
    variance_ratio: float | None
    trend_slope: float | None
    explanation: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d["regime"] = self.regime.value
        return d


@dataclass
class RegimeConfig:
    er_window: int = 20
    adx_window: int = 14
    vol_pct_window: int = 250
    trend_er: float = 0.30
    trend_adx: float = 20.0
    volatile_pct: float = 0.92
    quiet_pct: float = 0.08


def regime_features(df: pd.DataFrame, cfg: RegimeConfig = RegimeConfig()) -> pd.DataFrame:
    a = atr(df, 14)
    return pd.DataFrame({
        "er": efficiency_ratio(df["close"], cfg.er_window),
        "adx": adx(df, cfg.adx_window),
        "atr_pct": rolling_percentile(a, cfg.vol_pct_window),
        "vr": variance_ratio(df["close"], 4, min(100, max(30, len(df) // 4))),
        "slope": ema(df["close"], 50).diff(5) / a,
    }, index=df.index)


def classify_regime_series(df: pd.DataFrame, cfg: RegimeConfig = RegimeConfig()) -> pd.Series:
    f = regime_features(df, cfg)
    reg = pd.Series(Regime.UNKNOWN.value, index=df.index, dtype=object)
    trending = (f["er"] >= cfg.trend_er) & (f["adx"] >= cfg.trend_adx)
    reg[trending & (f["slope"] > 0)] = Regime.TRENDING_UP.value
    reg[trending & (f["slope"] <= 0)] = Regime.TRENDING_DOWN.value
    reg[~trending & f["er"].notna() & f["adx"].notna()] = Regime.RANGING.value
    reg[f["atr_pct"] >= cfg.volatile_pct] = Regime.VOLATILE.value
    reg[(f["atr_pct"] <= cfg.quiet_pct) & ~trending] = Regime.QUIET.value
    return reg


def classify_regime(df: pd.DataFrame, cfg: RegimeConfig = RegimeConfig()) -> RegimeState:
    f = regime_features(df, cfg).iloc[-1]
    reg = Regime(classify_regime_series(df, cfg).iloc[-1])

    def _f(x):
        return None if pd.isna(x) else float(x)

    expl = {
        Regime.TRENDING_UP: "directional: efficiency ratio and ADX above thresholds, EMA50 rising",
        Regime.TRENDING_DOWN: "directional: efficiency ratio and ADX above thresholds, EMA50 falling",
        Regime.RANGING: "non-directional: low efficiency ratio and/or weak ADX",
        Regime.VOLATILE: f"ATR in top {100 - cfg.volatile_pct * 100:.0f}% of trailing window",
        Regime.QUIET: f"ATR in bottom {cfg.quiet_pct * 100:.0f}% of trailing window",
        Regime.UNKNOWN: "insufficient history",
    }[reg]
    return RegimeState(reg, _f(f["er"]), _f(f["adx"]), _f(f["atr_pct"]), _f(f["vr"]), _f(f["slope"]), expl)


# ------------------------------------------------------------------ derived crosses
def derive_cross_close(leg1: pd.Series, leg2: pd.Series, op: str = "mul") -> pd.Series:
    """e.g. GBPJPY close = GBPUSD x USDJPY. Only CLOSES can be derived exactly when both
    legs are sampled at the same instant; highs/lows cannot. Use for analytics only."""
    j = pd.concat([leg1, leg2], axis=1, join="inner").dropna()
    s = j.iloc[:, 0] * j.iloc[:, 1] if op == "mul" else j.iloc[:, 0] / j.iloc[:, 1]
    s.attrs["derived"] = True
    return s
