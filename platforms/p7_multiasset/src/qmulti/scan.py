"""The market scan: fetch -> validate -> metrics -> rank (4 profiles) -> opportunities ->
summaries -> versioned snapshots.

Outputs (data/market/):
  latest.json                    full current state (what the terminal reads)
  snapshots/YYYY-MM-DD.json      one per day; files for PAST days are never rewritten
  rank_history.json              compact per-day ranks/scores per profile (append-only by date)
  bars/D1/<id>.json              last ~3 years of daily bars (chart fallback + provider cache)
  status.json                    provider attempts, failures, timings
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from qcore.jsonutil import jsonable
from qmarket.validation import DataValidator, clean_bars, detect_snapshot_close, rebuild_snapshot_bars

from . import futures as fut
from .history import engine_history
from .metrics import correlation, daily_metrics, hourly_metrics
from .opportunities import build_plan, main_risks
from .providers import ProviderChain, YahooProvider, default_chain
from .events import apply_event_risk, load_events
from .ranking import PROFILES, class_attractiveness, score_instrument
from .summary import avoid_list, market_summary, ranking_changes
from .universe import Asset, load_universe

log = logging.getLogger(__name__)
METHODOLOGY_VERSION = "1.0"
STALE_DAYS = {"crypto": 2, "forex": 4, "futures": 4, "commodity": 4, "stock": 5, "index": 5}


def _stale(a: Asset, last: pd.Timestamp, today: date) -> bool:
    return (pd.Timestamp(today) - last.tz_localize(None).normalize()).days > STALE_DAYS.get(a.asset_class, 5)


def prepare(df: pd.DataFrame, a: Asset) -> tuple[pd.DataFrame, dict]:
    """P1 validation + repair applied to every provider's bars."""
    info: dict = {}
    clean, log_ = clean_bars(df[["open", "high", "low", "close", "volume"]])
    info["cleaning"] = log_
    art = detect_snapshot_close(clean)
    if art["detected"] and not df.attrs.get("close_only"):
        clean = rebuild_snapshot_bars(clean)
        info["rebuilt_snapshot_close"] = True
    rep = DataValidator().validate_bars(clean, a.id, "D1", "multi")
    info["quality_score"], info["quality_passed"] = rep.score, rep.passed
    info["close_only"] = bool(df.attrs.get("close_only"))
    return clean, info


def run_scan(out_dir: str | Path, assets: list[Asset] | None = None, chain: ProviderChain | None = None, intraday: bool = True,
             today: date | None = None, with_history: bool = True, capital: float = 100_000.0, local_csv: str | Path | None = None,
             offline: bool = False) -> dict:
    t0 = time.time()
    out = Path(out_dir)
    (out / "snapshots").mkdir(parents=True, exist_ok=True)
    (out / "bars" / "D1").mkdir(parents=True, exist_ok=True)
    today = today or datetime.now(timezone.utc).date()
    assets = assets or load_universe()
    chain = chain or default_chain(out / "bars" / "D1", local_csv, offline=offline)
    yahoo = next((p for p in chain.providers if isinstance(p, YahooProvider)), None)
    rows, reports, closes = [], [], {}
    for a in assets:
        bars, rep = chain.daily(a)
        reports.append(vars(rep))
        if bars is None:
            log.info("no data for %s: %s", a.id, [x["status"] for x in rep.attempts])
            continue
        df, qinfo = prepare(bars.df, a)
        if len(df) < 60:
            continue
        roll = fut.roll_days_history(a.futures_root, df.index[0].date(), df.index[-1].date()) if a.futures_root in fut.SPECS else None
        m = daily_metrics(df, a.asset_class, roll)
        h1 = None
        if intraday and yahoo is not None:
            try:
                h1 = yahoo.intraday(a, "60m", "1mo").df
            except Exception as exc:
                rep.attempts.append({"provider": "yahoo_intraday", "status": "error", "error": str(exc)[:120]})
        m.update(hourly_metrics(h1) if h1 is not None else {})
        hist = engine_history(df, a.cost_bps) if with_history else None
        status = {"provider": bars.provider, "delay": bars.delayed, "fetched_at": bars.fetched_at, "last_bar": m["last_date"],
                  "stale": _stale(a, df.index[-1], today), **qinfo}
        rows.append({"asset": a, "metrics": m, "hist": hist, "status": status})
        closes[a.id] = df["close"]
        # chart fallback / provider cache: ~3 years of daily bars
        tail = df.iloc[-800:]
        (out / "bars" / "D1" / f"{a.id}.json").write_text(json.dumps({
            "id": a.id, "provider": bars.provider, "fetched_at": bars.fetched_at, "delay": bars.delayed,
            "bars": [[int(ts.timestamp()), *(None if v != v else round(float(v), 8) for v in r)] for ts, r in
                     zip(tail.index, tail[["open", "high", "low", "close", "volume"]].itertuples(index=False))]}, separators=(",", ":")))

    # relative strength percentiles inside each asset class
    rs_pct: dict[str, float] = {}
    by_cls: dict[str, list] = {}
    for r in rows:
        by_cls.setdefault(r["asset"].asset_class, []).append(r)
    for cls, rs in by_cls.items():
        vals = pd.Series({r["asset"].id: r["metrics"].get("chg_63d") for r in rs}).dropna()
        for k, v in vals.rank(pct=True).items():
            rs_pct[k] = float(v)

    events = load_events(out / "calendar" / "events.json")
    now_utc = datetime.now(timezone.utc)
    instruments = []
    for r in rows:
        a, m = r["asset"], r["metrics"]
        ranking, plans = {}, {}
        for prof in PROFILES:
            from .ranking import direction_of

            d, _ = direction_of(m)
            plan = build_plan(a, m, d, prof, capital)
            rk = score_instrument(a, m, prof, rs_pct.get(a.id), r["hist"], plan["risk_reward"] if plan else None, r["status"])
            ranking[prof] = vars(rk)
            plans[prof] = plan
        ev = apply_event_risk(a, ranking, events, now_utc)
        instruments.append({"id": a.id, "name": a.name, "yahoo": a.yahoo, "asset_class": a.asset_class, "group": a.group, "subclass": a.subclass,
                            "sector": a.sector, "currency": a.currency, "trading_hours": a.trading_hours, "cost_bps": a.cost_bps, "note": a.note,
                            "metrics": m, "history": r["hist"], "data_status": r["status"], "ranking": ranking, "plans": plans,
                            "events": ev, "risks": main_risks(a, m) + ([f"macro event: {ev[0]['currency']} {ev[0]['title']} in {ev[0]['hours_ahead']}h"] if ev else []),
                            "futures": fut.roll_info(a.futures_root, today) if a.futures_root in fut.SPECS else None})

    global_ranking, opportunities = {}, {}
    for prof in PROFILES:
        rows_p = sorted(({"id": i["id"], "name": i["name"], "group": i["group"], "score": i["ranking"][prof]["score"],
                          "direction": i["ranking"][prof]["direction"], "reliability": i["ranking"][prof]["reliability"]} for i in instruments),
                        key=lambda x: (-x["score"], x["id"]))
        for k, x in enumerate(rows_p, 1):
            x["rank"] = k
        global_ranking[prof] = rows_p
        opps = [{"id": i["id"], "name": i["name"], "group": i["group"], "score": i["ranking"][prof]["score"], "reliability": i["ranking"][prof]["reliability"],
                 "price": i["metrics"]["price"], "vol_20d": i["metrics"].get("vol_20d"), "plan": i["plans"][prof], "why": i["ranking"][prof]["why_high"],
                 "against": i["ranking"][prof]["why_low"], "risks": i["risks"], "history": i["history"]}
                for i in instruments if i["plans"][prof] and i["ranking"][prof]["score"] >= 60 and i["ranking"][prof]["reliability"] != "Low"
                and i["ranking"][prof]["direction"] != 0 and (i["plans"][prof]["risk_reward"] or 0) >= 1.5]
        opps.sort(key=lambda o: -o["score"])
        opportunities[prof] = {"count": len(opps), "items": opps[:15],
                               "message": None if opps else "NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED",
                               "criteria": "score >= 60, reliability Medium/High, clear direction, risk/reward >= 1.5"}

    snap = {
        "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"), "date": today.isoformat(), "methodology_version": METHODOLOGY_VERSION,
        "profiles": {k: {"label": v["label"], "hold": v["hold"], "weights": v["w"]} for k, v in PROFILES.items()},
        "counts": {"universe": len(assets), "with_data": len(instruments)},
        "instruments": instruments,
        "global_ranking": global_ranking,
        "class_attractiveness": {p: class_attractiveness([{"group": i["group"], "id": i["id"], **{k: i["ranking"][p][k] for k in ("score", "direction", "reliability")}}
                                                          for i in instruments]) for p in PROFILES},
        "opportunities": opportunities,
        "best_by_class": {p: {g: next((r for r in global_ranking[p] if r["group"] == g and r["direction"] != 0), None)
                              for g in sorted({i["group"] for i in instruments})} for p in PROFILES},
        "events_considered": len(events),
        "summaries": {p: market_summary(instruments, p) for p in ("daily", "weekly", "monthly")} if instruments else {},
        "avoid": avoid_list(instruments) if instruments else [],
        "correlation": correlation({k: v for k, v in closes.items()}, 60) if len(closes) > 1 else None,
        "disclaimer": "Delayed/unofficial data unless stated. Scores rank current quantitative conditions; they are not forecasts. "
                      "Backtested and hypothetical figures are labelled as such. Not investment advice.",
    }
    snap = jsonable(snap)
    snap["content_hash"] = hashlib.sha256(json.dumps({k: snap[k] for k in ("global_ranking",)}, sort_keys=True).encode()).hexdigest()[:16]
    prev = _previous_snapshot(out / "snapshots", today)
    snap["changes"] = {p: ranking_changes(snap, prev, p) for p in PROFILES}
    _write(out, snap, today)
    _log_scan(out, snap, today)
    status = {"as_of": snap["as_of"], "duration_s": round(time.time() - t0, 1), "providers": reports,
              "failures": [r for r in reports if r["used"] is None], "fallbacks": [r for r in reports if r["used"] and not r["used"].startswith("yahoo")]}
    (out / "status.json").write_text(json.dumps(jsonable(status), indent=1))
    return snap


def _previous_snapshot(folder: Path, today: date) -> dict | None:
    prev = sorted(p for p in folder.glob("*.json") if p.stem < today.isoformat())
    return json.loads(prev[-1].read_text()) if prev else None


def _write(out: Path, snap: dict, today: date) -> None:
    (out / "latest.json").write_text(json.dumps(snap, separators=(",", ":")))
    day = out / "snapshots" / f"{today.isoformat()}.json"
    day.write_text(json.dumps(snap, separators=(",", ":")))  # today's file is refreshed during the day; past days are never touched
    hist_p = out / "rank_history.json"
    hist = json.loads(hist_p.read_text()) if hist_p.exists() else {"days": {}}
    hist["days"][today.isoformat()] = {p: {r["id"]: [r["rank"], r["score"], r["direction"]] for r in snap["global_ranking"][p]} for p in PROFILES}
    hist_p.write_text(json.dumps(hist, separators=(",", ":")))
    idx = sorted(p.stem for p in (out / "snapshots").glob("*.json"))
    (out / "snapshots" / "index.json").write_text(json.dumps({"dates": [d for d in idx if d != "index"]}))


def _log_scan(out: Path, snap: dict, today: date) -> None:
    """Compact, append-only record of EVERY scan (the daily snapshot keeps the last scan of the day)."""
    p = out / "scans" / f"{today.isoformat()}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(p.read_text()) if p.exists() else {"date": today.isoformat(), "scans": []}
    if any(x["as_of"] == snap["as_of"] for x in doc["scans"]):
        return
    doc["scans"].append({
        "as_of": snap["as_of"],
        "ranking": {pr: [[r["id"], r["score"], r["direction"]] for r in rows[:30]] for pr, rows in snap["global_ranking"].items()},
        "opportunities": {pr: [{"id": o["id"], "dir": o["plan"]["direction"], "score": o["score"], "entry": o["plan"]["entry"], "stop": o["plan"]["stop"],
                                "target": o["plan"]["target"], "rr": o["plan"]["risk_reward"]} for o in v["items"]] for pr, v in snap["opportunities"].items()},
    })
    p.write_text(json.dumps(doc, separators=(",", ":")))
