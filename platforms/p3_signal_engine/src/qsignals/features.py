"""Multi-timeframe feature frame, aligned to the base timeframe WITHOUT look-ahead.

A higher-timeframe (HTF) value becomes visible on the base timeframe only once that HTF bar
has closed. Profiles:
  scalping: base M1, confirmations M5, M15, H1
  intraday: base M5, confirmations M15, H1
  swing:    base D1, confirmation W1   (used with daily data, e.g. the Yahoo files)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from qcore.indicators import adx, atr, bollinger_z, donchian, efficiency_ratio, ema, rolling_percentile, rsi
from qcore.timeutil import resample_ohlc
from qmarket.analytics import classify_regime_series

PROFILES: dict[str, list[str]] = {
    "scalping": ["M1", "M5", "M15", "H1"],
    "intraday": ["M5", "M15", "H1"],
    "swing": ["D1", "W1"],
}


def pivots(df: pd.DataFrame, k: int = 3) -> tuple[pd.Series, pd.Series]:
    """Fractal swing highs/lows confirmed k bars later (value appears at t+k, never earlier)."""
    h, l = df["high"], df["low"]
    win = 2 * k + 1
    ph = h.where(h == h.rolling(win, center=True).max())
    pl = l.where(l == l.rolling(win, center=True).min())
    return ph.shift(k), pl.shift(k)  # shift by k: confirmation delay


def indicator_frame(df: pd.DataFrame) -> pd.DataFrame:
    a = atr(df, 14)
    e20, e50 = ema(df["close"], 20), ema(df["close"], 50)
    hi20, lo20 = donchian(df, 20)
    ph, pl = pivots(df, 3)
    f = pd.DataFrame({
        "open": df["open"], "high": df["high"], "low": df["low"], "close": df["close"],
        "atr": a, "atr_pct": rolling_percentile(a, 250), "ema20": e20, "ema50": e50,
        "slope": np.sign(e50.diff(3)), "rsi": rsi(df["close"], 14), "bbz": bollinger_z(df["close"], 20),
        "hi20": hi20, "lo20": lo20, "adx": adx(df, 14), "er": efficiency_ratio(df["close"], 20),
        "roc10": df["close"] - df["close"].shift(10),
        "last_swing_high": ph.ffill(), "last_swing_low": pl.ffill(),
        "regime": classify_regime_series(df),
    }, index=df.index)
    # market structure: higher highs & higher lows (+1) / lower highs & lower lows (-1)
    sh = ph.dropna()
    sl = pl.dropna()
    hh = (sh.diff() > 0).astype(float) - (sh.diff() < 0).astype(float)
    hl = (sl.diff() > 0).astype(float) - (sl.diff() < 0).astype(float)
    f["structure"] = (hh.reindex(df.index).ffill().fillna(0) + hl.reindex(df.index).ffill().fillna(0)) / 2
    if "spread" in df.columns:
        f["spread"] = df["spread"]
    return f


def build_mtf(base: pd.DataFrame, profile: str) -> pd.DataFrame:
    """Base indicators + HTF indicators (prefixed '<TF>_') aligned causally to the base index."""
    tfs = PROFILES[profile]
    out = indicator_frame(base)
    for tf in tfs[1:]:
        h = resample_ohlc(base[[c for c in ("open", "high", "low", "close") if c in base]], tf)
        hf = indicator_frame(h)[["slope", "rsi", "atr", "regime", "structure", "er", "adx"]]
        if tf != "W1":
            hf = hf.shift(1)  # left-labelled bar: only the previous HTF bar is complete
        # W1 is right-labelled (period end) -> value is complete at its label
        hf = hf.reindex(out.index, method="ffill")
        out = out.join(hf.add_prefix(f"{tf}_"))
    out.attrs["profile"] = profile
    out.attrs["timeframes"] = tfs
    return out
