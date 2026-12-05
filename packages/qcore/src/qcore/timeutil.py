"""Timeframes, resampling and FX trading sessions (DST-aware)."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TIMEFRAMES: dict[str, str] = {
    "M1": "1min",
    "M5": "5min",
    "M15": "15min",
    "M30": "30min",
    "H1": "1h",
    "H4": "4h",
    "D1": "1D",
    "W1": "W-FRI",
}
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440, "W1": 10080}
# Bars per year used for annualisation (FX ~ 5 trading days x 24h, 52 weeks).
BARS_PER_YEAR = {
    "M1": 260 * 24 * 60,
    "M5": 260 * 24 * 12,
    "M15": 260 * 24 * 4,
    "M30": 260 * 24 * 2,
    "H1": 260 * 24,
    "H4": 260 * 6,
    "D1": 260,
    "W1": 52,
}

OHLC_AGG = {"open": "first", "high": "max", "low": "min", "close": "last"}


def ensure_utc_index(df: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(df.index, pd.DatetimeIndex):
        raise TypeError("expected DatetimeIndex")
    if df.index.tz is None:
        df = df.tz_localize("UTC")
    else:
        df = df.tz_convert("UTC")
    return df


def resample_ohlc(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Resample OHLC(+volume,+spread) bars to a higher timeframe without look-ahead.

    Bars are labelled by their OPEN time (label='left', closed='left'), consistent with
    how vendors stamp intraday bars. Empty periods (weekends) are dropped.
    """
    rule = TIMEFRAMES[timeframe]
    agg: dict[str, str] = {k: v for k, v in OHLC_AGG.items() if k in df.columns}
    if "volume" in df.columns:
        agg["volume"] = "sum"
    if "spread" in df.columns:
        agg["spread"] = "mean"
    if "spread_max" in df.columns:
        agg["spread_max"] = "max"
    if timeframe == "W1":
        out = df.resample(rule).agg(agg)
    else:
        out = df.resample(rule, label="left", closed="left").agg(agg)
    return out.dropna(subset=["open", "close"])


def infer_timeframe(index: pd.DatetimeIndex) -> str:
    if len(index) < 3:
        return "D1"
    step = pd.Series(index).diff().dropna().median()
    minutes = step / pd.Timedelta(minutes=1)
    best = min(TF_MINUTES, key=lambda k: abs(TF_MINUTES[k] - minutes))
    return best


# --------------------------------------------------------------------------- sessions
SESSIONS: dict[str, tuple[str, time, time]] = {
    # name: (tz, local open, local close)  -- conventional institutional hours
    "SYDNEY": ("Australia/Sydney", time(7, 0), time(16, 0)),
    "TOKYO": ("Asia/Tokyo", time(9, 0), time(18, 0)),
    "LONDON": ("Europe/London", time(8, 0), time(17, 0)),
    "NEW_YORK": ("America/New_York", time(8, 0), time(17, 0)),
}


def fx_market_open(ts: datetime) -> bool:
    """Spot FX trades ~Sun 17:00 New York -> Fri 17:00 New York."""
    ny = ts.astimezone(ZoneInfo("America/New_York"))
    wd, t = ny.weekday(), ny.time()
    if wd == 5:
        return False
    if wd == 6:
        return t >= time(17, 0)
    if wd == 4:
        return t < time(17, 0)
    return True


def active_sessions(ts: datetime) -> list[str]:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    if not fx_market_open(ts):
        return []
    out = []
    for name, (tz, start, end) in SESSIONS.items():
        local = ts.astimezone(ZoneInfo(tz))
        if local.weekday() < 5 and start <= local.time() < end:
            out.append(name)
    return out


def session_label(ts: datetime) -> str:
    s = active_sessions(ts)
    if not s:
        return "CLOSED" if not fx_market_open(ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)) else "OFF_HOURS"
    if "LONDON" in s and "NEW_YORK" in s:
        return "LONDON_NY_OVERLAP"
    if "TOKYO" in s and "LONDON" in s:
        return "TOKYO_LONDON_OVERLAP"
    if "LONDON" in s:
        return "LONDON"
    if "NEW_YORK" in s:
        return "NEW_YORK"
    if "TOKYO" in s:
        return "ASIA"
    return "ASIA" if "SYDNEY" in s else "OFF_HOURS"


def session_labels(index: pd.DatetimeIndex) -> pd.Series:
    """Vectorised-enough session labelling (cached per 15 minutes)."""
    idx = index.tz_convert("UTC") if index.tz is not None else index.tz_localize("UTC")
    keys = idx.floor("15min")
    cache: dict[pd.Timestamp, str] = {}
    labels = np.empty(len(idx), dtype=object)
    for i, k in enumerate(keys):
        lab = cache.get(k)
        if lab is None:
            lab = session_label(k.to_pydatetime())
            cache[k] = lab
        labels[i] = lab
    return pd.Series(labels, index=index, name="session")


def next_weekday_open(ts: datetime) -> datetime:
    t = ts
    while not fx_market_open(t):
        t += timedelta(minutes=15)
    return t
