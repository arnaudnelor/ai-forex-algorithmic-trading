"""Causal technical/statistical indicators. Value at bar t uses data up to and including t
only, so a decision taken on the close of t and executed at t+1 is look-ahead free."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False, min_periods=span).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50.0).where(up.notna())


def bollinger_z(s: pd.Series, n: int = 20) -> pd.Series:
    m = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return (s - m) / sd.replace(0, np.nan)


def donchian(df: pd.DataFrame, n: int) -> tuple[pd.Series, pd.Series]:
    """Channel of the PREVIOUS n bars (excludes current bar) -> breakout test is causal."""
    return df["high"].rolling(n, min_periods=n).max().shift(1), df["low"].rolling(n, min_periods=n).min().shift(1)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    pdi = 100 * plus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    mdi = 100 * minus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def efficiency_ratio(s: pd.Series, n: int = 20) -> pd.Series:
    """Kaufman ER: |net move| / path length in [0,1]. ~1 trending, ~0 choppy."""
    net = (s - s.shift(n)).abs()
    path = s.diff().abs().rolling(n, min_periods=n).sum()
    return net / path.replace(0, np.nan)


def realized_vol(close: pd.Series, n: int, periods_per_year: float) -> pd.Series:
    r = np.log(close).diff()
    return r.rolling(n, min_periods=n).std() * np.sqrt(periods_per_year)


def rolling_percentile(s: pd.Series, n: int) -> pd.Series:
    """Percentile rank (0-1) of the current value within the trailing window (causal)."""
    return s.rolling(n, min_periods=max(20, n // 4)).rank(pct=True)


def variance_ratio(close: pd.Series, q: int = 4, n: int = 100) -> pd.Series:
    """Lo-MacKinlay variance ratio on a rolling window. >1 trending, <1 mean-reverting."""
    r1 = np.log(close).diff()
    rq = np.log(close).diff(q)
    v1 = r1.rolling(n, min_periods=n).var()
    vq = rq.rolling(n, min_periods=n).var()
    return vq / (q * v1)


def zscore(s: pd.Series, n: int) -> pd.Series:
    return (s - s.rolling(n, min_periods=n).mean()) / s.rolling(n, min_periods=n).std().replace(0, np.nan)
