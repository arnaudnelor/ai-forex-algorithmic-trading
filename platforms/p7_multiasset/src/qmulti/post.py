"""Post-scan worker steps (run after `qmulti scan`):

  * track record   - follows every archived opportunity forward on real daily bars:
                     target hit / stop hit / still open / expired / invalidated. THEORETICAL
                     performance of the published plans (entry at the detection close), not trades.
  * portfolio risk - hypothetical book = current swing opportunities at 1 % risk each:
                     exposures, correlations, historical & Monte-Carlo VaR / CVaR, stress tests,
                     configurable limits (config/risk_limits.json) and their breaches.
  * alerts         - dated, de-duplicated alert log (alerts.json) + optional Telegram delivery
                     when QF_TELEGRAM_BOT_TOKEN / QF_TELEGRAM_CHAT_ID are set (GitHub secrets).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)
HOLD_DAYS = {"scalping": 1, "day": 1, "swing": 15, "position": 60}
DEFAULT_LIMITS = {"max_risk_per_trade_pct": 1.0, "max_portfolio_var99_pct": 4.0, "max_class_exposure_pct": {"Forex": 600.0, "default": 150.0},
                  "max_positions": 10, "max_pair_correlation": 0.85, "daily_loss_stop_pct": 3.0, "kill_switch": False}


def _bars(out: Path, iid: str) -> pd.DataFrame | None:
    p = out / "bars" / "D1" / f"{iid}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    df = pd.DataFrame(d["bars"], columns=["t", "open", "high", "low", "close", "volume"])
    df.index = pd.to_datetime(df["t"], unit="s", utc=True)
    return df.dropna(subset=["close"])


# ---------------------------------------------------------------- track record
def evaluate(plan: dict, detected: pd.Timestamp, bars: pd.DataFrame, hold_days: int, cost_r: float) -> dict:
    """Walk forward bar by bar after the detection day. Same-bar stop & target -> stop (conservative)."""
    d = 1 if plan["direction"] == "Bullish" else -1
    entry, stop, target = plan["entry"], plan["stop"], plan["target"]
    risk = abs(entry - stop) or 1e-12
    after = bars[bars.index.normalize() > detected.normalize()]
    for k, (ts, b) in enumerate(after.iterrows(), 1):
        hit_stop = (b["low"] <= stop) if d > 0 else (b["high"] >= stop)
        hit_tgt = (b["high"] >= target) if d > 0 else (b["low"] <= target)
        if hit_stop:
            return {"outcome": "stop", "exit_date": ts.date().isoformat(), "bars_held": k, "r": round(-1 - cost_r, 3)}
        if hit_tgt:
            return {"outcome": "target", "exit_date": ts.date().isoformat(), "bars_held": k, "r": round(abs(target - entry) / risk - cost_r, 3)}
        if k >= hold_days:
            r = d * (b["close"] - entry) / risk - cost_r
            return {"outcome": "expired", "exit_date": ts.date().isoformat(), "bars_held": k, "r": round(r, 3)}
    last = after["close"].iloc[-1] if len(after) else entry
    return {"outcome": "open", "exit_date": None, "bars_held": len(after), "r_mark": round(d * (last - entry) / risk, 3)}


def track_record(out: Path) -> dict:
    snaps = sorted(p for p in (out / "snapshots").glob("*.json") if p.stem != "index")
    rows, cache = [], {}
    prev_ids: dict[str, set] = {}
    for p in snaps:
        s = json.loads(p.read_text())
        detected = pd.Timestamp(s["as_of"])
        for prof, o in (s.get("opportunities") or {}).items():
            ids = set()
            for it in o.get("items", []):
                plan = it.get("plan")
                if not plan:
                    continue
                ids.add(it["id"])
                if it["id"] not in cache:
                    cache[it["id"]] = _bars(out, it["id"])
                b = cache[it["id"]]
                res = evaluate(plan, detected, b, HOLD_DAYS.get(prof, 15), plan.get("costs_in_R") or 0) if b is not None else {"outcome": "no data"}
                rows.append({"date": s["date"], "detected_at": s["as_of"], "profile": prof, "id": it["id"], "group": it["group"], "direction": plan["direction"],
                             "score": it["score"], "entry": plan["entry"], "stop": plan["stop"], "target": plan["target"], "rr": plan["risk_reward"], **res})
            # opportunities present in the previous archived day but gone today -> invalidated (criteria no longer met)
            for gone in sorted(prev_ids.get(prof, set()) - ids):
                rows.append({"date": s["date"], "detected_at": s["as_of"], "profile": prof, "id": gone, "event": "invalidated", "outcome": "invalidated"})
            prev_ids[prof] = ids
    closed = [r for r in rows if r.get("outcome") in ("stop", "target", "expired")]
    rs = pd.Series([r["r"] for r in closed], dtype=float)
    wins, losses = rs[rs > 0], rs[rs <= 0]
    eq = rs.cumsum()
    summary = {"plans": sum(1 for r in rows if "entry" in r), "closed": len(closed), "open": sum(1 for r in rows if r.get("outcome") == "open"),
               "invalidated": sum(1 for r in rows if r.get("outcome") == "invalidated"),
               "win_rate": float((rs > 0).mean()) if len(rs) else None, "avg_r": float(rs.mean()) if len(rs) else None,
               "payoff_ratio": float(wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else None,
               "total_r": float(rs.sum()) if len(rs) else 0.0, "max_drawdown_r": float((eq - eq.cummax()).min()) if len(eq) else 0.0}
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "label": "THEORETICAL follow-up of published plans on daily bars (entry at detection close, stop first if both touched the same day, estimated costs deducted). Not simulated fills, not real trades.",
           "summary": summary, "rows": rows}
    (out / "track_record.json").write_text(json.dumps(doc, separators=(",", ":"), default=str))
    return doc


# ---------------------------------------------------------------- portfolio risk
def portfolio_risk(out: Path, limits_path: Path | None = None, profile: str = "swing", capital: float = 100_000.0) -> dict:
    limits = {**DEFAULT_LIMITS, **(json.loads(limits_path.read_text()) if limits_path and limits_path.exists() else {})}
    s = json.loads((out / "latest.json").read_text())
    items = (s.get("opportunities", {}).get(profile, {}).get("items") or [])[: int(limits["max_positions"])]
    pos, rets = [], {}
    for it in items:
        b = _bars(out, it["id"])
        if b is None or len(b) < 120:
            continue
        sign = 1 if it["plan"]["direction"] == "Bullish" else -1
        notional = sign * float(it["plan"]["position_notional"])
        pos.append({"id": it["id"], "group": it["group"], "direction": it["plan"]["direction"], "notional": round(notional, 2),
                    "risk_amount": it["plan"]["risk_amount"], "risk_pct": round(100 * it["plan"]["risk_amount"] / capital, 2)})
        rets[it["id"]] = b["close"].pct_change()
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "capital": capital, "profile": profile, "limits": limits,
           "label": "HYPOTHETICAL book: the current opportunity plans held together at their planned size. Not a real or simulated account.",
           "positions": pos}
    if pos:
        R = pd.DataFrame(rets).dropna().iloc[-500:]
        w = np.array([p["notional"] for p in pos if p["id"] in R.columns])
        pnl = R.values @ w
        q = lambda a, x: float(-np.quantile(a, x))
        cvar = lambda a, x: float(-a[a <= np.quantile(a, x)].mean())
        cov = np.cov(R.values.T) if R.shape[1] > 1 else np.array([[R.values.var()]])
        sd = float(np.sqrt(w @ cov @ w))
        rng = np.random.default_rng(7)
        mc = rng.multivariate_normal(np.zeros(len(w)), cov, 20000) @ w
        by_cls: dict[str, float] = {}
        for p in pos:
            by_cls[p["group"]] = by_cls.get(p["group"], 0) + abs(p["notional"])
        corr = R.corr().round(2)
        pairs = sorted(((a, b, float(corr.loc[a, b])) for i, a in enumerate(corr.columns) for b in corr.columns[i + 1:]), key=lambda x: -abs(x[2]))
        worst5 = pd.Series(pnl).rolling(5).sum().min()
        shocks = {"Equities -10%": {"Stocks": -0.10, "Indices": -0.10, "Futures": -0.06}, "USD +3% (vs all)": {"Forex": -0.03},
                  "Oil -20%": {"Commodities": -0.12}, "Crypto -30%": {"Crypto": -0.30}}
        stress = {k: round(sum(p["notional"] * v.get(p["group"], 0.0) for p in pos), 2) for k, v in shocks.items()}
        stress["worst historical 1-day (sample)"] = round(float(pnl.min()), 2)
        stress["worst historical 5-day (sample)"] = round(float(worst5), 2)
        doc.update({
            "sample": {"from": R.index[0].date().isoformat(), "to": R.index[-1].date().isoformat(), "days": len(R)},
            "gross_exposure": round(float(np.abs(w).sum()), 2), "net_exposure": round(float(w.sum()), 2),
            "exposure_by_class_pct": {k: round(100 * v / capital, 1) for k, v in by_cls.items()},
            "daily_vol": round(sd, 2), "daily_vol_pct": round(100 * sd / capital, 3),
            "var": {"hist_95": round(q(pnl, 0.05), 2), "hist_99": round(q(pnl, 0.01), 2), "cvar_95": round(cvar(pnl, 0.05), 2), "cvar_99": round(cvar(pnl, 0.01), 2),
                    "mc_99": round(q(mc, 0.01), 2), "param_99": round(2.326 * sd, 2)},
            "top_correlations": [{"a": a, "b": b, "rho": r} for a, b, r in pairs[:8]],
            "stress": stress,
        })
        br = []
        if 100 * doc["var"]["hist_99"] / capital > limits["max_portfolio_var99_pct"]:
            br.append(f"portfolio VaR99 {100 * doc['var']['hist_99'] / capital:.2f}% > limit {limits['max_portfolio_var99_pct']}%")
        lim = limits["max_class_exposure_pct"]
        for k, v in doc["exposure_by_class_pct"].items():
            cap = lim.get(k, lim.get("default", 150.0)) if isinstance(lim, dict) else float(lim)
            if v > cap:
                br.append(f"{k} exposure {v}% of capital > limit {cap}%")
        for p in pos:
            if p["risk_pct"] > limits["max_risk_per_trade_pct"]:
                br.append(f"{p['id']} risk {p['risk_pct']}% > {limits['max_risk_per_trade_pct']}%")
        for a, b, r in pairs:
            if abs(r) > limits["max_pair_correlation"]:
                br.append(f"{a}/{b} correlation {r} beyond ±{limits['max_pair_correlation']}")
        doc["breaches"] = br
    else:
        doc["breaches"] = []
    (out / "portfolio_risk.json").write_text(json.dumps(doc, default=str))
    return doc


# ---------------------------------------------------------------- alerts
SEV = {"info": 0, "warning": 1, "critical": 2}


def build_alerts(out: Path, prev: dict | None, risk: dict | None, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    s = json.loads((out / "latest.json").read_text())
    status = json.loads((out / "status.json").read_text()) if (out / "status.json").exists() else {}
    a: list[dict] = []
    add = lambda kind, sev, title, detail="", ids=(): a.append({"kind": kind, "severity": sev, "title": title, "detail": detail, "instruments": list(ids)})
    by_id = {i["id"]: i for i in s.get("instruments", [])}
    for prof in ("day", "swing"):
        for it in (s.get("opportunities", {}).get(prof, {}).get("items") or [])[:5]:
            if it["score"] >= 75:
                add("opportunity", "info", f"{prof}: {it['name']} {it['plan']['direction']} score {it['score']:.0f}", f"entry {it['plan']['entry_zone']} stop {it['plan']['stop']} target {it['plan']['target']}", [it["id"]])
    if prev:
        pr = {r["id"]: r for r in prev.get("global_ranking", {}).get("swing", [])}
        for r in s.get("global_ranking", {}).get("swing", [])[:25]:
            p = pr.get(r["id"])
            if p and p["direction"] and r["direction"] and p["direction"] != r["direction"]:
                add("direction_change", "warning", f"{r['name']}: bias flipped {'Bearish→Bullish' if r['direction'] > 0 else 'Bullish→Bearish'}", "swing profile", [r["id"]])
        for it in (prev.get("opportunities", {}).get("swing", {}).get("items") or []):
            cur = by_id.get(it["id"])
            if cur:
                lo, hi = sorted(it["plan"]["entry_zone"])
                if lo <= cur["metrics"]["price"] <= hi:
                    add("entry_zone", "info", f"{it['name']} is inside the entry zone of its earlier plan", f"price {cur['metrics']['price']:.5g} in [{lo:.5g}, {hi:.5g}]", [it["id"]])
    for i in s.get("instruments", []):
        z = i["metrics"].get("move_z_1d")
        if z is not None and abs(z) >= 3:
            add("volatility", "warning", f"{i['name']}: abnormal move {z:+.1f}σ today", f"range/ATR {i['metrics'].get('tr_over_atr', 0):.1f}", [i["id"]])
        for ev in i.get("events", [])[:1]:
            if ev["hours_ahead"] <= 24:
                add("event", "warning", f"{ev['currency']} {ev['title']} in {ev['hours_ahead']}h", "high-impact calendar event", [i["id"]])
    for f in status.get("failures", []):
        add("data_source", "warning", f"no data for {f['asset_id']}", "; ".join(f"{x['provider']}: {x.get('error') or x['status']}" for x in f["attempts"])[:200], [f["asset_id"]])
    na = out / "news_alerts.json"
    if na.exists():
        for x in json.loads(na.read_text()).get("alerts", []):
            add(x["kind"], x["severity"], x["title"], x.get("detail", ""), x.get("instruments", []))
    for b in (risk or {}).get("breaches", []):
        add("risk_limit", "critical", "risk limit reached", b)
    # merge same-key alerts (e.g. one event touching 10 instruments)
    merged: dict[str, dict] = {}
    for x in a:
        k = hashlib.sha1(f"{x['kind']}|{x['title']}".encode()).hexdigest()[:12]
        if k in merged:
            merged[k]["instruments"] = sorted(set(merged[k]["instruments"]) | set(x["instruments"]))
        else:
            merged[k] = {**x, "key": k, "at": now.isoformat(timespec="minutes")}
    return list(merged.values())


def write_alerts(out: Path, new: list[dict], keep: int = 1000) -> list[dict]:
    p = out / "alerts.json"
    log_ = json.loads(p.read_text()) if p.exists() else {"alerts": []}
    recent = {x["key"] for x in log_["alerts"] if x["at"] >= (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="minutes")}
    fresh = [x for x in new if x["key"] not in recent]  # the same alert is not repeated within 24 h
    log_["alerts"] = (fresh + log_["alerts"])[:keep]
    log_["updated"] = datetime.now(timezone.utc).isoformat(timespec="minutes")
    p.write_text(json.dumps(log_, separators=(",", ":")))
    return fresh


def send_telegram(alerts: list[dict], min_severity: str = "warning", transport=None) -> dict:
    tok, chat = os.environ.get("QF_TELEGRAM_BOT_TOKEN"), os.environ.get("QF_TELEGRAM_CHAT_ID")
    sel = [x for x in alerts if SEV[x["severity"]] >= SEV.get(min_severity, 1)][:15]
    if not tok or not chat:
        return {"sent": 0, "skipped": len(sel), "reason": "Telegram not configured (QF_TELEGRAM_BOT_TOKEN / QF_TELEGRAM_CHAT_ID)"}
    if not sel:
        return {"sent": 0, "reason": "nothing above threshold"}
    import httpx

    text = "QuantForge alerts (analysis only)\n" + "\n".join(f"[{x['severity'].upper()}] {x['title']}" + (f" — {x['detail']}" if x["detail"] else "") for x in sel)
    client = transport or httpx.Client(timeout=10)
    r = client.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True})
    return {"sent": len(sel) if r.status_code == 200 else 0, "status": r.status_code}


def run_post(out: str | Path, limits: str | Path | None = "config/risk_limits.json") -> dict:
    out = Path(out)
    tr = track_record(out)
    risk = portfolio_risk(out, Path(limits) if limits else None)
    snaps = sorted(p for p in (out / "snapshots").glob("*.json") if p.stem != "index")
    latest_date = json.loads((out / "latest.json").read_text())["date"]
    prev = next((json.loads(p.read_text()) for p in reversed(snaps) if p.stem < latest_date), None)
    fresh = write_alerts(out, build_alerts(out, prev, risk))
    tg = send_telegram(fresh, os.environ.get("QF_TELEGRAM_MIN_SEVERITY", "warning"))
    log.info("post: %s plans tracked, %s breaches, %s new alerts, telegram %s", tr["summary"]["plans"], len(risk.get("breaches", [])), len(fresh), tg)
    return {"track": tr["summary"], "breaches": risk.get("breaches"), "alerts": len(fresh), "telegram": tg}
