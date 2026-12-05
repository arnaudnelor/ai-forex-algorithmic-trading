"""Futures contract calendar: listing cycles, approximate last-trading / roll dates.

Rules follow the exchanges' published conventions but DO NOT model exchange holidays; dates
can be off by a business day around holidays - always confirm with CME/ICE before trading.
The data series used for analytics are Yahoo continuous front-month contracts (unadjusted):
prices jump at rolls, so returns on roll dates are excluded from volatility and momentum.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

MONTH_CODES = {1: "F", 2: "G", 3: "H", 4: "J", 5: "K", 6: "M", 7: "N", 8: "Q", 9: "U", 10: "V", 11: "X", 12: "Z"}
Q = (3, 6, 9, 12)


def is_bday(d: date) -> bool:
    """Weekdays except the fixed-date holidays observed by every US exchange (Christmas, New Year).
    Other exchange holidays are NOT modelled."""
    return d.weekday() < 5 and (d.month, d.day) not in ((12, 25), (1, 1))


def bdays_before(d: date, n: int) -> date:
    x = d
    while n > 0:
        x -= timedelta(days=1)
        if is_bday(x):
            n -= 1
    return x


def last_bday(y: int, m: int) -> date:
    d = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    while not is_bday(d):
        d -= timedelta(days=1)
    return d


def nth_weekday(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def prev_month(y: int, m: int) -> tuple[int, int]:
    return (y - 1, 12) if m == 1 else (y, m - 1)


def _ltd(rule: str, y: int, m: int) -> date:
    if rule == "third_friday":
        return nth_weekday(y, m, 4, 3)
    if rule == "two_bd_before_third_wed":
        return bdays_before(nth_weekday(y, m, 2, 3), 2)
    if rule == "treasury":  # 7th business day preceding the last business day of the month
        return bdays_before(last_bday(y, m), 7)
    if rule == "cl":  # 3 business days before the 25th of the month preceding delivery;
        py, pm = prev_month(y, m)  # 4 business days before it when the 25th is not a business day (CME rule)
        d25 = date(py, pm, 25)
        return bdays_before(d25, 3 if is_bday(d25) else 4)
    if rule == "ng":  # 3 business days before the first day of the delivery month
        return bdays_before(date(y, m, 1), 3)
    if rule == "brent":  # last business day of the second month preceding delivery
        py, pm = prev_month(*prev_month(y, m))
        return last_bday(py, pm)
    if rule == "metals":  # third-last business day of the delivery month
        return bdays_before(last_bday(y, m), 2)
    if rule == "grains":  # business day prior to the 15th calendar day
        return bdays_before(date(y, m, 15), 1)
    if rule == "ice_softs":  # approx: ~ 8 business days before the last business day
        return bdays_before(last_bday(y, m), 8)
    raise ValueError(rule)


@dataclass(frozen=True)
class Spec:
    root: str
    exchange: str
    months: tuple[int, ...]
    ltd_rule: str
    roll_bdays_before: int  # roll this many business days before the reference date
    roll_ref: str  # "ltd" | "fnd" (first notice ~ last bday of previous month)
    multiplier: str
    tick: str


SPECS = {s.root: s for s in [
    Spec("ES", "CME", Q, "third_friday", 6, "ltd", "$50 x index", "0.25 = $12.50"),
    Spec("NQ", "CME", Q, "third_friday", 6, "ltd", "$20 x index", "0.25 = $5.00"),
    Spec("YM", "CBOT", Q, "third_friday", 6, "ltd", "$5 x index", "1 = $5.00"),
    Spec("RTY", "CME", Q, "third_friday", 6, "ltd", "$50 x index", "0.10 = $5.00"),
    Spec("ZN", "CBOT", Q, "treasury", 2, "fnd", "$100,000 face", "1/64 pt = $15.625"),
    Spec("ZB", "CBOT", Q, "treasury", 2, "fnd", "$100,000 face", "1/32 pt = $31.25"),
    Spec("ZF", "CBOT", Q, "treasury", 2, "fnd", "$100,000 face", "1/128 pt = $7.8125"),
    Spec("6E", "CME", Q, "two_bd_before_third_wed", 5, "ltd", "EUR 125,000", "0.00005 = $6.25"),
    Spec("6J", "CME", Q, "two_bd_before_third_wed", 5, "ltd", "JPY 12,500,000", "0.0000005 = $6.25"),
    Spec("6C", "CME", Q, "two_bd_before_third_wed", 5, "ltd", "CAD 100,000", "0.00005 = $5.00"),
    Spec("CL", "NYMEX", tuple(range(1, 13)), "cl", 3, "ltd", "1,000 bbl", "0.01 = $10.00"),
    Spec("BZ", "ICE", tuple(range(1, 13)), "brent", 3, "ltd", "1,000 bbl", "0.01 = $10.00"),
    Spec("NG", "NYMEX", tuple(range(1, 13)), "ng", 3, "ltd", "10,000 MMBtu", "0.001 = $10.00"),
    Spec("RB", "NYMEX", tuple(range(1, 13)), "ng", 3, "ltd", "42,000 gal", "0.0001 = $4.20"),
    Spec("GC", "COMEX", (2, 4, 6, 8, 10, 12), "metals", 2, "fnd", "100 troy oz", "0.10 = $10.00"),
    Spec("SI", "COMEX", (3, 5, 7, 9, 12), "metals", 2, "fnd", "5,000 troy oz", "0.005 = $25.00"),
    Spec("HG", "COMEX", (3, 5, 7, 9, 12), "metals", 2, "fnd", "25,000 lb", "0.0005 = $12.50"),
    Spec("PL", "NYMEX", (1, 4, 7, 10), "metals", 2, "fnd", "50 troy oz", "0.10 = $5.00"),
    Spec("PA", "NYMEX", (3, 6, 9, 12), "metals", 2, "fnd", "100 troy oz", "0.50 = $50.00"),
    Spec("ZC", "CBOT", (3, 5, 7, 9, 12), "grains", 2, "fnd", "5,000 bu", "1/4 cent = $12.50"),
    Spec("ZW", "CBOT", (3, 5, 7, 9, 12), "grains", 2, "fnd", "5,000 bu", "1/4 cent = $12.50"),
    Spec("ZS", "CBOT", (1, 3, 5, 7, 8, 9, 11), "grains", 2, "fnd", "5,000 bu", "1/4 cent = $12.50"),
    Spec("KC", "ICE", (3, 5, 7, 9, 12), "ice_softs", 2, "fnd", "37,500 lb", "0.05 cent = $18.75"),
    Spec("CC", "ICE", (3, 5, 7, 9, 12), "ice_softs", 2, "fnd", "10 metric t", "$1 = $10.00"),
    Spec("SB", "ICE", (3, 5, 7, 10), "ice_softs", 2, "ltd", "112,000 lb", "0.01 cent = $11.20"),
    Spec("CT", "ICE", (3, 5, 7, 10, 12), "ice_softs", 2, "fnd", "50,000 lb", "0.01 cent = $5.00"),
]}


def _roll_date(s: Spec, y: int, m: int) -> date:
    if s.roll_ref == "fnd":
        py, pm = prev_month(y, m)
        ref = last_bday(py, pm)  # first notice day ~ last business day of the month before delivery
    else:
        ref = _ltd(s.ltd_rule, y, m)
    return bdays_before(ref, s.roll_bdays_before)


def contracts(root: str, start: date, n: int = 3) -> list[dict]:
    s = SPECS[root]
    out = []
    y, m = start.year, start.month
    for _ in range(36):
        if m in s.months:
            ltd, roll = _ltd(s.ltd_rule, y, m), _roll_date(s, y, m)
            if ltd >= start:
                out.append({"code": f"{root}{MONTH_CODES[m]}{str(y)[-2:]}", "month": f"{y}-{m:02d}", "last_trade": ltd.isoformat(), "roll_date": roll.isoformat()})
                if len(out) == n:
                    break
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def roll_info(root: str, today: date) -> dict:
    s = SPECS[root]
    cs = contracts(root, today, 3)
    active = next((c for c in cs if date.fromisoformat(c["roll_date"]) > today), cs[-1])
    front = cs[0]
    return {"root": root, "exchange": s.exchange, "multiplier": s.multiplier, "tick": s.tick,
            "listing_months": "".join(MONTH_CODES[m] for m in s.months), "front": front, "recommended_active": active,
            "days_to_roll": (date.fromisoformat(front["roll_date"]) - today).days,
            "days_to_expiry": (date.fromisoformat(front["last_trade"]) - today).days,
            "in_roll_window": date.fromisoformat(front["roll_date"]) <= today <= date.fromisoformat(front["last_trade"]),
            "methodology": "Continuous front-month (Yahoo =F), unadjusted. Roll to next listed month "
                           f"{s.roll_bdays_before} business days before {'first notice' if s.roll_ref == 'fnd' else 'last trade'}. "
                           "Holiday calendar not modelled - confirm with the exchange.",
            "next_contracts": cs}


def roll_days_history(root: str, start: date, end: date) -> set[pd.Timestamp]:
    """Approximate dates on which a continuous front-month series switches contract (the
    vendor typically switches near expiry): these daily returns are excluded."""
    s = SPECS[root]
    days = set()
    y = start.year
    while y <= end.year:
        for m in s.months:
            ltd = _ltd(s.ltd_rule, y, m)
            for k in range(0, 3):  # vendor switch day uncertain -> exclude a small window
                days.add(pd.Timestamp(ltd + timedelta(days=k), tz="UTC"))
        y += 1
    return days
