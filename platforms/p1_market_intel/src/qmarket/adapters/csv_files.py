"""CSV loaders.

`load_yahoo_csv` reads the yfinance-export layout found in the user's
FOREX_MAJOR_PAIRS_CSV folder:

    Date,Open,High,Low,Close,Adj_Close,Volume
    ,EURUSD=X,EURUSD=X,...        <- ticker row
    2021-01-21,1.21153,...

Yahoo FX bars are MID-ish indicative quotes (no bid/ask, Volume is always 0). Bars are
stamped at the calendar date; we store them at 00:00 UTC of that date as D1 bars.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from qcore.instruments import normalize_symbol

_SYMBOL_IN_NAME = re.compile(r"([A-Z]{6})")


def symbol_from_filename(path: str | Path) -> str:
    m = _SYMBOL_IN_NAME.search(Path(path).name.upper())
    if not m:
        raise ValueError(f"cannot infer symbol from {path}")
    return normalize_symbol(m.group(1))


def load_yahoo_csv(path: str | Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    first = raw.iloc[0]
    if pd.isna(first.iloc[0]) or str(first.iloc[1]).endswith("=X"):
        raw = raw.iloc[1:]
    raw = raw.rename(columns=str.lower)
    df = pd.DataFrame(
        {
            "open": pd.to_numeric(raw["open"], errors="coerce"),
            "high": pd.to_numeric(raw["high"], errors="coerce"),
            "low": pd.to_numeric(raw["low"], errors="coerce"),
            "close": pd.to_numeric(raw["close"], errors="coerce"),
            "volume": pd.to_numeric(raw.get("volume"), errors="coerce") if "volume" in raw else None,
        }
    )
    df.index = pd.DatetimeIndex(pd.to_datetime(raw["date"].astype(str)), name="ts").tz_localize("UTC")
    df = df.sort_index()
    if "volume" in df and (df["volume"].fillna(0) == 0).all():
        df["volume"] = float("nan")  # Yahoo FX has no volume: store NULL, not a fake 0
    df.attrs["source"] = "yahoo_csv"
    df.attrs["price_type"] = "mid"
    return df


def load_generic_csv(path: str | Path, ts_col: str = "ts", tz: str = "UTC", rename: dict[str, str] | None = None) -> pd.DataFrame:
    """CSV with columns ts, open, high, low, close[, volume, spread] (names mappable)."""
    raw = pd.read_csv(path)
    if rename:
        raw = raw.rename(columns=rename)
    raw.columns = [c.lower() for c in raw.columns]
    idx = pd.DatetimeIndex(pd.to_datetime(raw[ts_col.lower()]))
    idx = idx.tz_localize(tz) if idx.tz is None else idx
    df = raw.drop(columns=[ts_col.lower()]).set_index(idx.tz_convert("UTC").rename("ts")).sort_index()
    keep = [c for c in ["open", "high", "low", "close", "volume", "spread"] if c in df.columns]
    df = df[keep].apply(pd.to_numeric, errors="coerce")
    df.attrs["source"] = "csv"
    return df


def load_folder(folder: str | Path, pattern: str = "*.csv") -> dict[str, pd.DataFrame]:
    out = {}
    for p in sorted(Path(folder).glob(pattern)):
        if ".ipynb_checkpoints" in p.parts:
            continue
        out[symbol_from_filename(p)] = load_yahoo_csv(p)
    return out
