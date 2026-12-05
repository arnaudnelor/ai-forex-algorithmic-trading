"""Dukascopy historical tick data (free, no account) -> ticks -> M1 bid/ask bars.

Data layout (public datafeed):
  https://datafeed.dukascopy.com/datafeed/{SYMBOL}/{YYYY}/{MM0}/{DD}/{HH}h_ticks.bi5
  - MM0 is the ZERO-BASED month (January = 00)
  - file = LZMA-compressed sequence of 20-byte big-endian records:
      uint32 ms_since_hour, uint32 ask_points, uint32 bid_points, float32 ask_vol, float32 bid_vol
  - price = points / 10**digits (digits = 5 for most pairs, 3 for JPY quotes)
  - an empty (0-byte) file means no ticks that hour (weekend / holiday)

Terms: Dukascopy data is provided for personal use; check their terms before redistribution.
Network status: cannot be exercised inside the build sandbox; run `qmarket dukascopy` locally.
"""
from __future__ import annotations

import asyncio
import logging
import lzma
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from qcore.instruments import REGISTRY

log = logging.getLogger(__name__)
BASE_URL = "https://datafeed.dukascopy.com/datafeed"
_REC = struct.Struct(">3I2f")


def hour_url(symbol: str, hour: datetime) -> str:
    h = hour.astimezone(timezone.utc)
    return f"{BASE_URL}/{symbol.upper()}/{h.year:04d}/{h.month - 1:02d}/{h.day:02d}/{h.hour:02d}h_ticks.bi5"


def digits_for(symbol: str) -> int:
    return 3 if REGISTRY.get(symbol).quote == "JPY" else 5


def decode_bi5(payload: bytes, hour: datetime, symbol: str) -> pd.DataFrame:
    if not payload:
        return pd.DataFrame(columns=["bid", "ask", "bid_volume", "ask_volume"])
    raw = lzma.decompress(payload)
    n = len(raw) // _REC.size
    arr = np.frombuffer(raw[: n * _REC.size], dtype=np.dtype([("ms", ">u4"), ("ask", ">u4"), ("bid", ">u4"), ("av", ">f4"), ("bv", ">f4")]))
    scale = 10 ** digits_for(symbol)
    base = pd.Timestamp(hour.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0))
    idx = base + pd.to_timedelta(arr["ms"].astype("int64"), unit="ms")
    return pd.DataFrame(
        {"bid": arr["bid"] / scale, "ask": arr["ask"] / scale, "bid_volume": arr["bv"].astype(float), "ask_volume": arr["av"].astype(float)},
        index=pd.DatetimeIndex(idx, name="ts"),
    )


def encode_bi5(df: pd.DataFrame, hour: datetime, symbol: str) -> bytes:
    """Inverse of decode_bi5 - used by tests to verify the decoder byte-for-byte."""
    scale = 10 ** digits_for(symbol)
    base = pd.Timestamp(hour)
    buf = b"".join(
        _REC.pack(int((ts - base) / pd.Timedelta(milliseconds=1)), round(r.ask * scale), round(r.bid * scale), float(r.ask_volume), float(r.bid_volume))
        for ts, r in zip(df.index, df.itertuples(index=False))
    )
    return lzma.compress(buf, format=lzma.FORMAT_ALONE)


def ticks_to_bars(ticks: pd.DataFrame, rule: str = "1min") -> pd.DataFrame:
    """Mid OHLC + mean/max spread + tick count (a liquidity proxy)."""
    mid = (ticks["bid"] + ticks["ask"]) / 2
    spr = ticks["ask"] - ticks["bid"]
    g = pd.DataFrame({"mid": mid, "spr": spr})
    res = g.resample(rule, label="left", closed="left")
    out = pd.DataFrame(
        {
            "open": res["mid"].first(),
            "high": res["mid"].max(),
            "low": res["mid"].min(),
            "close": res["mid"].last(),
            "spread": res["spr"].mean(),
            "spread_max": res["spr"].max(),
            "volume": res["mid"].count().astype(float),  # tick count, NOT traded volume
        }
    ).dropna(subset=["open"])
    out.attrs["source"] = "dukascopy"
    return out


class DukascopyDownloader:
    def __init__(self, cache_dir: str | Path, concurrency: int = 8, timeout: float = 30.0) -> None:
        self.cache_dir = Path(cache_dir)
        self.concurrency = concurrency
        self.timeout = timeout

    def _cache_path(self, symbol: str, hour: datetime) -> Path:
        return self.cache_dir / symbol / f"{hour:%Y/%m/%d/%H}h.bi5"

    async def _fetch(self, client, sem: asyncio.Semaphore, symbol: str, hour: datetime) -> pd.DataFrame:
        cp = self._cache_path(symbol, hour)
        if cp.exists():
            return decode_bi5(cp.read_bytes(), hour, symbol)
        async with sem:
            for attempt in range(4):
                try:
                    r = await client.get(hour_url(symbol, hour))
                    if r.status_code == 404:
                        payload = b""
                    else:
                        r.raise_for_status()
                        payload = r.content
                    cp.parent.mkdir(parents=True, exist_ok=True)
                    cp.write_bytes(payload)
                    return decode_bi5(payload, hour, symbol)
                except Exception as exc:  # retry with backoff
                    wait = 2**attempt
                    log.warning("dukascopy %s %s failed (%s); retry in %ss", symbol, hour, exc, wait)
                    await asyncio.sleep(wait)
        raise RuntimeError(f"dukascopy download failed for {symbol} {hour}")

    async def download_ticks(self, symbol: str, start: datetime, end: datetime) -> pd.DataFrame:
        import httpx

        hours = []
        h = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        while h < end:
            if h.weekday() != 5:  # Saturday has no FX ticks
                hours.append(h)
            h += timedelta(hours=1)
        sem = asyncio.Semaphore(self.concurrency)
        async with httpx.AsyncClient(timeout=self.timeout, headers={"User-Agent": "quantforge/0.1"}) as client:
            parts = await asyncio.gather(*(self._fetch(client, sem, symbol, hh) for hh in hours))
        parts = [p for p in parts if len(p)]
        if not parts:
            return pd.DataFrame(columns=["bid", "ask", "bid_volume", "ask_volume"])
        df = pd.concat(parts).sort_index()
        df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index
        return df
