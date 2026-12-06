"""Market-data providers with automatic failover.

Order per asset (first that returns validated data wins, every attempt is recorded):
  1. Yahoo Finance chart API (free, unofficial, no key; delayed for many exchanges) - all classes
  2. Stooq daily CSV (free; US stocks & FX)                                          - fallback
  3. Binance public klines (free; crypto spot vs USDT)                                - fallback
  4. Frankfurter / ECB reference rates (free; FX daily CLOSE only, no OHLC)           - last-resort FX
  5. Local cache (last successful bars saved by a previous scan)                      - keeps the app usable
The source actually used, its delay status and timestamps travel with the data to the UI.
Network status: none of these endpoints is reachable from the build sandbox; the parsers are
unit-tested with schema fixtures and the scheduled GitHub Action exercises them for real.
"""
from __future__ import annotations

import io
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

import numpy as np
import pandas as pd

from .universe import Asset

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (QuantForge research; personal use)"}


@dataclass
class Bars:
    df: pd.DataFrame  # index UTC DatetimeIndex; open high low close volume
    provider: str
    delayed: str  # "delayed" | "end_of_day" | "near_real_time_unofficial" | "cached"
    fetched_at: str
    meta: dict = field(default_factory=dict)

    @property
    def last_ts(self) -> str | None:
        return str(self.df.index[-1]) if len(self.df) else None


class Provider(Protocol):
    name: str

    def daily(self, a: Asset, years: int = 5) -> Bars | None: ...


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows without a real close (never interpolate) and enforce the OHLC envelope."""
    df = df.dropna(subset=["close"])
    df = df[df["close"] > 0]
    for c in ("open", "high", "low"):
        df[c] = df[c].fillna(df["close"])
    df["high"] = df[["open", "high", "low", "close"]].max(axis=1)
    df["low"] = df[["open", "high", "low", "close"]].min(axis=1)
    if "volume" not in df:
        df["volume"] = np.nan
    return df[~df.index.duplicated(keep="last")].sort_index()


# ------------------------------------------------------------------ Yahoo
def parse_yahoo_chart(payload: dict, intraday: bool = False) -> tuple[pd.DataFrame, dict]:
    ch = payload.get("chart") or {}
    if ch.get("error"):
        raise ValueError(f"yahoo error: {ch['error']}")
    res = (ch.get("result") or [None])[0]
    if not res or not res.get("timestamp"):
        raise ValueError("yahoo: empty result")
    q = res["indicators"]["quote"][0]
    idx = pd.to_datetime(np.asarray(res["timestamp"], dtype="int64"), unit="s", utc=True)
    df = pd.DataFrame({k: pd.to_numeric(pd.Series(q.get(k, [None] * len(idx))), errors="coerce").to_numpy(dtype=float)
                       for k in ("open", "high", "low", "close", "volume")}, index=idx)
    meta = res.get("meta", {})
    if not intraday:  # daily bars: stamp at the exchange-local trading date
        tz = meta.get("exchangeTimezoneName") or "UTC"
        df.index = pd.DatetimeIndex(df.index.tz_convert(tz).date).tz_localize("UTC")
    return _clean(df), meta


class YahooProvider:
    name = "yahoo"
    base = "https://query1.finance.yahoo.com/v8/finance/chart/"

    def __init__(self, client=None, retries: int = 2) -> None:
        self.client, self.retries = client, retries

    def _get(self, symbol: str, params: dict) -> dict:
        import httpx

        c = self.client or httpx.Client(timeout=20, headers=UA)
        last = None
        for k in range(self.retries + 1):
            try:
                r = c.get(self.base + symbol, params=params)
                if r.status_code == 429:
                    time.sleep(2 * (k + 1))
                    last = RuntimeError("rate limited")
                    continue
                r.raise_for_status()
                return r.json()
            except Exception as exc:  # network / http errors -> retry then give up
                last = exc
        raise RuntimeError(f"yahoo {symbol}: {last}")

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        df, meta = parse_yahoo_chart(self._get(a.yahoo, {"range": f"{years}y", "interval": "1d", "includePrePost": "false"}))
        delay = meta.get("exchangeDataDelayedBy")
        status = f"delayed_{delay}min" if delay else "delayed_unofficial"  # never labelled real-time
        return Bars(df, self.name, status, _now(), {k: meta.get(k) for k in ("currency", "exchangeName", "instrumentType", "regularMarketPrice",
                                                                               "regularMarketTime", "exchangeTimezoneName")})

    def intraday(self, a: Asset, interval: str = "60m", rng: str = "1mo") -> Bars | None:
        df, meta = parse_yahoo_chart(self._get(a.yahoo, {"range": rng, "interval": interval}), intraday=True)
        return Bars(df, self.name, "delayed", _now(), {"interval": interval})


# ------------------------------------------------------------------ Stooq
def parse_stooq_csv(text: str) -> pd.DataFrame:
    if not text.strip() or text.lower().startswith("no data") or "Date" not in text.splitlines()[0]:
        raise ValueError("stooq: no data")
    raw = pd.read_csv(io.StringIO(text))
    raw.columns = [c.lower() for c in raw.columns]
    df = raw.rename(columns={"date": "ts"}).set_index("ts")
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index)).tz_localize("UTC")
    return _clean(df[[c for c in ("open", "high", "low", "close", "volume") if c in df]].astype(float))


class StooqProvider:
    name = "stooq"

    def __init__(self, client=None) -> None:
        self.client = client

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        if not a.stooq:
            return None
        import httpx

        c = self.client or httpx.Client(timeout=20, headers=UA)
        r = c.get("https://stooq.com/q/d/l/", params={"s": a.stooq, "i": "d"})
        r.raise_for_status()
        df = parse_stooq_csv(r.text)
        return Bars(df.iloc[-years * 262:], self.name, "end_of_day", _now())


# ------------------------------------------------------------------ Binance
def parse_binance_klines(rows: list) -> pd.DataFrame:
    if not rows:
        raise ValueError("binance: empty")
    df = pd.DataFrame([[r[0], r[1], r[2], r[3], r[4], r[5]] for r in rows], columns=["t", "open", "high", "low", "close", "volume"])
    df.index = pd.to_datetime(df.pop("t"), unit="ms", utc=True).dt.normalize()
    return _clean(df.astype(float))


class BinanceProvider:
    name = "binance"

    def __init__(self, client=None) -> None:
        self.client = client

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        if not a.binance:
            return None
        import httpx

        c = self.client or httpx.Client(timeout=20, headers=UA)
        r = c.get("https://api.binance.com/api/v3/klines", params={"symbol": a.binance, "interval": "1d", "limit": 1000})
        r.raise_for_status()
        return Bars(parse_binance_klines(r.json()), self.name, "near_real_time_unofficial", _now(), {"note": "USDT quote used as USD proxy"})


# ------------------------------------------------------------------ Frankfurter (ECB)
def parse_frankfurter(payload: dict, base: str, quote: str) -> pd.DataFrame:
    rates = payload.get("rates") or {}
    if not rates:
        raise ValueError("frankfurter: empty")
    s = pd.Series({pd.Timestamp(d, tz="UTC"): v[quote] for d, v in rates.items() if quote in v}).sort_index()
    df = pd.DataFrame({"open": s, "high": s, "low": s, "close": s, "volume": np.nan})
    df.attrs["close_only"] = True  # NO intraday range: OHLC collapsed - flagged in the UI
    return df


class FrankfurterProvider:
    name = "frankfurter_ecb"

    def __init__(self, client=None) -> None:
        self.client = client

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        if a.asset_class != "forex":
            return None
        import httpx

        base, quote = a.id[:3], a.id[3:]
        start = (pd.Timestamp.now("UTC") - pd.Timedelta(days=365 * years)).date()
        c = self.client or httpx.Client(timeout=20, headers=UA)
        r = c.get(f"https://api.frankfurter.dev/v1/{start}..", params={"from": base, "to": quote})
        r.raise_for_status()
        return Bars(parse_frankfurter(r.json(), base, quote), self.name, "end_of_day_reference_rate_close_only", _now())


# ------------------------------------------------------------------ cache & local files
class CacheProvider:
    """Last successful bars written by a previous scan (data/market/bars/D1/<id>.json)."""

    name = "cache"

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        p = self.folder / f"{a.id}.json"
        if not p.exists():
            return None
        d = json.loads(p.read_text())
        df = pd.DataFrame(d["bars"], columns=["t", "open", "high", "low", "close", "volume"])
        df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
        return Bars(_clean(df.astype(float)), f"cache({d.get('provider', '?')})", "cached", d.get("fetched_at", "?"))


class LocalCSVProvider:
    """The user's Yahoo daily FX files (data/raw/yahoo_daily), rebuilt by P1's artifact fix."""

    name = "local_csv"

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        from qmarket.adapters.csv_files import load_yahoo_csv
        from qmarket.validation import clean_bars, detect_snapshot_close, rebuild_snapshot_bars

        p = self.folder / f"{a.id}_5Y_CLEAN.csv"
        if a.asset_class != "forex" or not p.exists():
            return None
        df, _ = clean_bars(load_yahoo_csv(p))
        if detect_snapshot_close(df)["detected"]:
            df = rebuild_snapshot_bars(df)
        df["volume"] = np.nan
        return Bars(df[["open", "high", "low", "close", "volume"]], self.name, "historical_file", _now())


# ------------------------------------------------------------------ chain
@dataclass
class FetchReport:
    asset_id: str
    used: str | None
    attempts: list[dict]


class ProviderChain:
    def __init__(self, providers: list) -> None:
        self.providers = providers

    def daily(self, a: Asset, years: int = 5, min_bars: int = 60) -> tuple[Bars | None, FetchReport]:
        attempts = []
        for p in self.providers:
            t0 = time.time()
            try:
                b = p.daily(a, years)
                if b is None:
                    attempts.append({"provider": p.name, "status": "not_applicable"})
                    continue
                if len(b.df) < min_bars:
                    attempts.append({"provider": p.name, "status": f"too_few_bars({len(b.df)})"})
                    continue
                attempts.append({"provider": p.name, "status": "ok", "bars": len(b.df), "ms": int((time.time() - t0) * 1000)})
                return b, FetchReport(a.id, p.name, attempts)
            except Exception as exc:
                attempts.append({"provider": p.name, "status": "error", "error": str(exc)[:160]})
        return None, FetchReport(a.id, None, attempts)


class YahooHourlyAggProvider(YahooProvider):
    """24-hour markets only (FX, crypto): when Yahoo has no usable daily series for a symbol but does
    publish hourly bars (e.g. CNH=X), daily bars are BUILT from those real hourly bars (UTC days).
    Labelled as aggregated; never used for exchange-traded assets with sessions."""
    name = "yahoo_hourly_agg"

    def daily(self, a: Asset, years: int = 5) -> Bars | None:
        if a.asset_class not in ("forex", "crypto"):
            return None
        df, meta = parse_yahoo_chart(self._get(a.yahoo, {"range": "730d", "interval": "60m"}), intraday=True)
        if df.empty:
            return None
        agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
        if "volume" in df:
            agg["volume"] = "sum"
        d = df.resample("1D").agg(agg).dropna(subset=["close"])
        return Bars(d, self.name, "delayed_unofficial_aggregated_from_hourly_utc_days", _now(), {"note": "daily bars aggregated from Yahoo hourly bars (UTC days)"})


def default_chain(cache_dir: str | Path, local_csv: str | Path | None = None, offline: bool = False) -> ProviderChain:
    ps: list = []
    if not offline:
        ps += [YahooProvider(), YahooHourlyAggProvider(), StooqProvider(), BinanceProvider(), FrankfurterProvider()]
    if local_csv:
        ps.append(LocalCSVProvider(local_csv))
    ps.append(CacheProvider(cache_dir))
    return ProviderChain(ps)
