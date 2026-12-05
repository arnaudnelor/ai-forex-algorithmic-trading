"""Economic calendar sources.

1. ForexFactory weekly JSON (free, unofficial, may change without notice):
     https://nfs.faireconomy.media/ff_calendar_thisweek.json
   Fields: title, country (currency code), date (ISO 8601 with offset), impact, forecast, previous.
2. Manual CSV (always works offline): ts,currency,title,impact[,forecast,previous,actual]

Status: parsers tested offline; the HTTP fetch is not reachable from the build sandbox.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
IMPACT_MAP = {"high": "HIGH", "medium": "MEDIUM", "low": "LOW", "holiday": "HOLIDAY", "non-economic": "LOW"}


def _event_id(ts: datetime, ccy: str, title: str) -> str:
    return hashlib.sha1(f"{ts.isoformat()}|{ccy}|{title}".encode()).hexdigest()[:24]


def parse_forexfactory(items: list[dict]) -> list[dict]:
    out = []
    for it in items:
        try:
            ts = pd.Timestamp(it["date"]).tz_convert("UTC").to_pydatetime()
        except Exception:
            continue
        ccy = str(it.get("country", "")).upper()
        title = str(it.get("title", "")).strip()
        out.append(dict(
            event_id=_event_id(ts, ccy, title), ts=ts, currency=ccy, title=title,
            impact=IMPACT_MAP.get(str(it.get("impact", "")).lower(), "LOW"),
            forecast=it.get("forecast") or None, previous=it.get("previous") or None, actual=it.get("actual") or None,
            source="forexfactory",
        ))
    return out


async def fetch_forexfactory(url: str = FF_URL) -> list[dict]:
    import httpx

    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "quantforge/0.1"}) as c:
        r = await c.get(url)
        r.raise_for_status()
        return parse_forexfactory(r.json())


def load_calendar_csv(path: str | Path) -> list[dict]:
    df = pd.read_csv(path)
    out = []
    for r in df.itertuples(index=False):
        ts = pd.Timestamp(r.ts)
        ts = (ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")).to_pydatetime()
        out.append(dict(event_id=_event_id(ts, r.currency, r.title), ts=ts, currency=str(r.currency).upper(), title=r.title,
                        impact=str(r.impact).upper(), forecast=getattr(r, "forecast", None), previous=getattr(r, "previous", None),
                        actual=getattr(r, "actual", None), source="manual_csv"))
    return out


def events_near(events: list[dict], ts: datetime, currencies: set[str], before_min: int = 30, after_min: int = 30,
                impacts: tuple[str, ...] = ("HIGH",)) -> list[dict]:
    """Events affecting `currencies` whose time is within [ts-after, ts+before]."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    lo, hi = ts - timedelta(minutes=after_min), ts + timedelta(minutes=before_min)
    res = []
    for e in events:
        ets = e["ts"] if e["ts"].tzinfo else e["ts"].replace(tzinfo=timezone.utc)
        if e["impact"] in impacts and e["currency"] in currencies and lo <= ets <= hi:
            res.append(e)
    return res
