"""Macro-event context for the ranking.

High-impact calendar events (from the archived economic calendar, data/market/calendar/events.json)
that fall inside a profile's holding window reduce that instrument's score by a fixed, disclosed
factor and are listed as a reason. They never change the direction: an event is a risk, not a signal.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

EVENT_FACTOR = 0.93
WINDOW_H = {"scalping": 12, "day": 24, "swing": 72, "position": 0}
INDEX_CCY = {"IDX_GSPC": "USD", "IDX_NDX": "USD", "IDX_DJI": "USD", "IDX_RUT": "USD", "IDX_GDAXI": "EUR", "IDX_FCHI": "EUR", "IDX_STOXX50E": "EUR",
             "IDX_FTSE": "GBP", "IDX_N225": "JPY", "IDX_GSPTSE": "CAD", "IDX_HSI": "CNY", "IDX_AXJO": "AUD"}
FUT_CCY = {"6E": ("EUR", "USD"), "6J": ("JPY", "USD"), "6C": ("CAD", "USD")}


def currencies(a) -> tuple[str, ...]:
    if a.asset_class == "forex" and len(a.id) == 6:
        return tuple({a.id[:3].replace("CNH", "CNY"), a.id[3:].replace("CNH", "CNY")})
    if a.id in INDEX_CCY:
        return (INDEX_CCY[a.id],)
    if a.id in FUT_CCY:
        return FUT_CCY[a.id]
    if a.asset_class == "stock":
        return ((a.currency or "USD").upper(),)
    if a.asset_class in ("commodity", "futures"):
        return ("USD",)
    return ()


def load_events(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    try:
        return [e for e in json.loads(p.read_text()).get("events", []) if str(e.get("impact", "")).lower() == "high"]
    except (ValueError, OSError):
        return []


def upcoming_for(a, events: list[dict], now: datetime, hours: int) -> list[dict]:
    if hours <= 0 or not events:
        return []
    ccy = set(currencies(a))
    end = now + timedelta(hours=hours)
    out = []
    for e in events:
        try:
            t = datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if e.get("currency") in ccy and now <= t <= end:
            out.append({"date": t.isoformat(timespec="minutes"), "currency": e["currency"], "title": e["title"], "hours_ahead": round((t - now).total_seconds() / 3600, 1)})
    return sorted(out, key=lambda x: x["date"])


def apply_event_risk(a, ranking: dict, events: list[dict], now: datetime | None = None) -> list[dict]:
    """Mutates ranking[profile] (score, why_low, penalties); returns the events found in the widest window."""
    now = now or datetime.now(timezone.utc)
    widest = []
    for prof, rk in ranking.items():
        ev = upcoming_for(a, events, now, WINDOW_H.get(prof, 0))
        if not ev:
            continue
        rk["score"] = round(rk["score"] * EVENT_FACTOR, 2)
        txt = f"high-impact event in {ev[0]['hours_ahead']}h: {ev[0]['currency']} {ev[0]['title']}" + (f" (+{len(ev) - 1} more)" if len(ev) > 1 else "")
        rk["why_low"] = [txt, *rk.get("why_low", [])][:4]
        rk.setdefault("penalties", []).append(f"macro event risk x{EVENT_FACTOR}")
        if len(ev) > len(widest):
            widest = ev
    return widest
