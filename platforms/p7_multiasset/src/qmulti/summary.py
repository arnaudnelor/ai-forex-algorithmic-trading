"""Daily / weekly / monthly market summaries and day-over-day ranking changes."""
from __future__ import annotations

import numpy as np


def _top(rows: list[dict], key: str, n: int = 5, reverse: bool = True) -> list[dict]:
    v = [r for r in rows if r["metrics"].get(key) is not None]
    v.sort(key=lambda r: r["metrics"][key], reverse=reverse)
    return [{"id": r["id"], "name": r["name"], "group": r["group"], key: r["metrics"][key]} for r in v[:n]]


def market_summary(instruments: list[dict], period: str = "daily") -> dict:
    key = {"daily": "chg_1d", "weekly": "chg_5d", "monthly": "chg_21d"}[period]
    by_group: dict[str, list[dict]] = {}
    for r in instruments:
        by_group.setdefault(r["group"], []).append(r)
    groups = {}
    for g, rs in by_group.items():
        vals = [r["metrics"].get(key) for r in rs if r["metrics"].get(key) is not None]
        groups[g] = {"avg_change": float(np.mean(vals)) if vals else None, "advancers": int(sum(v > 0 for v in vals)), "decliners": int(sum(v < 0 for v in vals)),
                     "best": _top(rs, key, 1), "worst": _top(rs, key, 1, False)}
    unusual = [{"id": r["id"], "name": r["name"], "group": r["group"], "move_z_1d": r["metrics"].get("move_z_1d"), "tr_over_atr": r["metrics"].get("tr_over_atr")}
               for r in instruments if abs(r["metrics"].get("move_z_1d") or 0) >= 2.5 or (r["metrics"].get("tr_over_atr") or 0) >= 2.0]
    mom = sorted([r for r in instruments if r["ranking"]["swing"]["direction"] != 0],
                 key=lambda r: -abs(r["metrics"].get("mom_t_63") or 0))[:8]
    return {"period": period, "change_key": key, "top_gainers": _top(instruments, key, 8), "top_losers": _top(instruments, key, 8, False),
            "by_group": groups, "unusual_volatility": unusual,
            "strongest_momentum": [{"id": r["id"], "name": r["name"], "group": r["group"], "mom_t_63": r["metrics"].get("mom_t_63"),
                                    "direction": r["ranking"]["swing"]["direction"]} for r in mom]}


def avoid_list(instruments: list[dict], profile: str = "swing", n: int = 12) -> list[dict]:
    out = []
    for r in instruments:
        rk = r["ranking"][profile]
        reasons = list(rk["penalties"])
        if rk["reliability"] == "Low":
            reasons += [f"low reliability: {', '.join(rk['reliability_reasons'])}"]
        if (r["metrics"].get("vol_percentile") or 0) >= 0.95:
            reasons.append("volatility at an extreme of its 2-year range")
        if rk["score"] < 35 or reasons:
            out.append({"id": r["id"], "name": r["name"], "group": r["group"], "score": rk["score"], "reasons": reasons or [f"weak score ({rk['score']:.0f}): " + ", ".join(rk["why_low"][:3])]})
    return sorted(out, key=lambda x: x["score"])[:n]


def ranking_changes(today: dict, previous: dict | None, profile: str = "swing", top_n: int = 10) -> dict:
    if not previous:
        return {"available": False, "note": "no previous snapshot yet"}
    t = {r["id"]: r["rank"] for r in today["global_ranking"][profile]}
    p = {r["id"]: r["rank"] for r in previous.get("global_ranking", {}).get(profile, [])}
    moves = [{"id": k, "rank": v, "previous_rank": p.get(k), "change": (p[k] - v) if k in p else None} for k, v in t.items()]
    top_t = {k for k, v in t.items() if v <= top_n}
    top_p = {k for k, v in p.items() if v <= top_n}
    return {"available": True, "previous_as_of": previous.get("as_of"), "entered_top": sorted(top_t - top_p), "left_top": sorted(top_p - top_t),
            "biggest_risers": sorted([m for m in moves if m["change"]], key=lambda m: -m["change"])[:8],
            "biggest_fallers": sorted([m for m in moves if m["change"]], key=lambda m: m["change"])[:8]}
