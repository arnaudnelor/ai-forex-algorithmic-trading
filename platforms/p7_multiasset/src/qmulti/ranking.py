"""GLOBAL OPPORTUNITY RANKING - transparent, reproducible scoring.

Score (0-100) = 100 x sum_i(weight_i x component_i) x penalty, components in [0, 1].
Components are ABSOLUTE functions of an instrument's own data (not ranks), so the same data
always produces the same score, and scores are comparable across days and asset classes.
Only relative_strength uses the instrument's asset-class peers (percentile).

Components
  momentum        risk-adjusted return over the profile horizon (t-stat), in the trade direction
  trend           efficiency ratio + ADX + moving-average alignment, in the trade direction
  rel_strength    percentile of 63-day return among same-class peers (inverted for shorts)
  vol_condition   1 inside the profile's preferred volatility-percentile band, decays outside
  liquidity       asset-class specific (dollar volume for stocks; structural priors for FX/futures)
  cost_efficiency expected move over the holding period vs. estimated round-trip cost
  risk_reward     from the opportunity's structural stop and target (capped at 3R)
  regime_fit      current regime supports the profile's style (trend vs. reversion vs. chaos)
  history         out-of-sample expectancy of the qsignals engines on THIS instrument (lower CI)
Penalty (multiplicative): overextension (RSI extremes, > 2.5 ATR from EMA20, 5-day move > 3 sigma)
-> "do not chase"; stale data; neutral direction (score capped at 45).
Historical performance is evidence about past behaviour of the rules, not a forecast.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

PROFILES: dict[str, dict] = {
    "scalping": {"label": "Scalping", "hold": "minutes to hours", "hold_days": 0.25, "needs_intraday": True, "mom": "h1_mom_t_24",
                 "vol_band": (0.30, 0.85), "stop_atr": 1.0, "target_r": 1.5, "atr_key": "h1",
                 "w": {"momentum": 0.10, "trend": 0.15, "rel_strength": 0.0, "vol_condition": 0.15, "liquidity": 0.20,
                       "cost_efficiency": 0.25, "risk_reward": 0.05, "regime_fit": 0.05, "history": 0.05}},
    "day": {"label": "Day trading", "hold": "intraday (< 1 day)", "hold_days": 1, "needs_intraday": True, "mom": "mom_t_5",
            "vol_band": (0.30, 0.90), "stop_atr": 1.5, "target_r": 2.0, "atr_key": "h1",
            "w": {"momentum": 0.15, "trend": 0.20, "rel_strength": 0.05, "vol_condition": 0.15, "liquidity": 0.15,
                  "cost_efficiency": 0.15, "risk_reward": 0.05, "regime_fit": 0.05, "history": 0.05}},
    "swing": {"label": "Swing trading", "hold": "3 to 15 trading days", "hold_days": 8, "needs_intraday": False, "mom": "mom_t_21",
              "vol_band": (0.20, 0.85), "stop_atr": 2.0, "target_r": 2.0, "atr_key": "d1",
              "w": {"momentum": 0.20, "trend": 0.20, "rel_strength": 0.10, "vol_condition": 0.10, "liquidity": 0.05,
                    "cost_efficiency": 0.05, "risk_reward": 0.10, "regime_fit": 0.05, "history": 0.15}},
    "position": {"label": "Position trading", "hold": "1 to 3 months", "hold_days": 42, "needs_intraday": False, "mom": "mom_t_126_skip5",
                 "vol_band": (0.10, 0.80), "stop_atr": 3.0, "target_r": 3.0, "atr_key": "d1",
                 "w": {"momentum": 0.25, "trend": 0.20, "rel_strength": 0.15, "vol_condition": 0.10, "liquidity": 0.05,
                       "cost_efficiency": 0.05, "risk_reward": 0.05, "regime_fit": 0.05, "history": 0.10}},
}
LABELS = {"momentum": "momentum", "trend": "trend strength", "rel_strength": "relative strength", "vol_condition": "volatility conditions",
          "liquidity": "liquidity", "cost_efficiency": "cost efficiency", "risk_reward": "risk/reward", "regime_fit": "market regime",
          "history": "historical rule performance"}
for _p in PROFILES.values():
    assert abs(sum(_p["w"].values()) - 1) < 1e-9


def sigmoid(x: float, k: float = 1.0) -> float:
    return 1 / (1 + math.exp(-k * x))


def direction_of(m: dict) -> tuple[int, list[str]]:
    """+1 bullish / -1 bearish / 0 neutral from four independent trend votes (need 3 of 4)."""
    votes = {
        "EMA50 slope": np.sign(m.get("ema50_slope_atr") or 0),
        "63-day return": np.sign(m.get("chg_63d") or 0),
        "MACD histogram": np.sign(m.get("macd_hist") or 0),
        "price vs SMA200": np.sign((m["price"] - m["sma200"]) if m.get("sma200") else 0),
    }
    s = sum(votes.values())
    d = 1 if s >= 2 and sum(v > 0 for v in votes.values()) >= 3 else -1 if s <= -2 and sum(v < 0 for v in votes.values()) >= 3 else 0
    return d, [f"{k} {'up' if v > 0 else 'down' if v < 0 else 'flat'}" for k, v in votes.items()]


def liquidity_score(a, m: dict) -> float:
    cls, sub = a.asset_class, (a.subclass or "")
    if cls == "stock":
        dv = m.get("avg_dollar_volume_20d")
        if not dv:
            return 0.4
        return float(np.clip((math.log10(dv) - math.log10(2e7)) / (math.log10(5e9) - math.log10(2e7)), 0, 1))
    if cls == "forex":
        return 1.0 if sub == "major" else 0.75
    if cls == "futures":
        return 1.0 if sub in ("equity_index", "interest_rate") else 0.85
    if cls == "commodity":
        return {"energy": 0.9, "metal": 0.85, "agriculture": 0.6}.get(sub, 0.7)
    if cls == "index":
        return 0.6  # cash index is not directly tradable: execution via futures/CFDs/ETFs
    if cls == "crypto":
        return 0.85 if a.id in ("BTC", "ETH") else 0.55
    return 0.5


@dataclass
class Ranked:
    id: str
    profile: str
    score: float
    direction: int
    components: dict
    penalties: list[str] = field(default_factory=list)
    reliability: str = "Low"
    reliability_reasons: list[str] = field(default_factory=list)
    why_high: list[str] = field(default_factory=list)
    why_low: list[str] = field(default_factory=list)


def score_instrument(a, m: dict, profile: str, rs_pct: float | None, hist: dict | None, opp_rr: float | None, data_status: dict) -> Ranked:
    P = PROFILES[profile]
    d, votes = direction_of(m)
    sgn = d if d != 0 else (1 if (m.get("chg_21d") or 0) >= 0 else -1)
    comp: dict[str, float] = {}
    mom = m.get(P["mom"])
    comp["momentum"] = sigmoid(sgn * mom, 1.2) if mom is not None else 0.5
    er, ad = m.get("er20") or 0, m.get("adx14") or 0
    align = 0.0
    if m.get("ema20") and m.get("ema50") and m.get("sma200"):
        px = m["price"]
        bull = (px > m["ema20"]) + (m["ema20"] > m["ema50"]) + (m["ema50"] > m["sma200"])
        align = (bull if sgn > 0 else 3 - bull) / 3
    t = 0.4 * min(1.0, er / 0.5) + 0.3 * min(1.0, ad / 40) + 0.3 * align
    if P["atr_key"] == "h1" and m.get("h1_trend"):
        t = 0.6 * t + 0.4 * (1.0 if m["h1_trend"] == sgn else 0.0)
    comp["trend"] = t
    comp["rel_strength"] = (rs_pct if sgn > 0 else 1 - rs_pct) if rs_pct is not None else 0.5
    vp = m.get("vol_percentile")
    lo, hi = P["vol_band"]
    comp["vol_condition"] = 0.5 if vp is None else (1.0 if lo <= vp <= hi else max(0.0, 1 - (lo - vp) / 0.2 if vp < lo else 1 - (vp - hi) / 0.15))
    comp["liquidity"] = liquidity_score(a, m)
    atrp = (m.get("h1_atr_pct") if P["atr_key"] == "h1" else m.get("atr_pct")) or 0
    move_bps = atrp * 1e4 * math.sqrt(max(P["hold_days"], 0.25) * (7 if P["atr_key"] == "h1" else 1))
    comp["cost_efficiency"] = float(np.clip(1 - a.cost_bps / (0.25 * move_bps), 0, 1)) if move_bps > 0 else 0.0
    comp["risk_reward"] = float(np.clip((opp_rr or 0) / 3, 0, 1))
    reg = m.get("regime", "UNKNOWN")
    if profile in ("swing", "position", "day"):
        fit = {"TRENDING_UP": 1.0 if sgn > 0 else 0.2, "TRENDING_DOWN": 1.0 if sgn < 0 else 0.2, "RANGING": 0.45, "QUIET": 0.5, "VOLATILE": 0.25}
    else:
        fit = {"TRENDING_UP": 0.7, "TRENDING_DOWN": 0.7, "RANGING": 0.7, "QUIET": 0.3, "VOLATILE": 0.4}
    comp["regime_fit"] = fit.get(reg, 0.3)
    if hist and hist.get("n_trades", 0) >= 20 and hist.get("expectancy_r_ci_low") is not None:
        comp["history"] = sigmoid(hist["expectancy_r_ci_low"] * 4)  # CI-low > 0 -> > 0.5
    else:
        comp["history"] = 0.3  # unvalidated: below neutral on purpose
    raw = sum(P["w"][k] * comp[k] for k in P["w"])
    penalties, factor = [], 1.0
    rsi_ = m.get("rsi14") or 50
    if (sgn > 0 and rsi_ > 78) or (sgn < 0 and rsi_ < 22):
        penalties.append(f"overextended: RSI {rsi_:.0f} - do not chase")
        factor *= 0.75
    de = m.get("dist_ema20_atr") or 0
    if abs(de) > 2.5 and np.sign(de) == sgn:
        penalties.append(f"price {abs(de):.1f} ATR from EMA20 - stretched")
        factor *= 0.8
    if abs(m.get("move_z_1d") or 0) > 3:
        penalties.append(f"abnormal 1-day move ({m['move_z_1d']:+.1f} sigma) - wait for confirmation")
        factor *= 0.85
    if P["needs_intraday"] and not m.get("h1_last"):
        penalties.append("no intraday data - intraday profile unreliable")
        factor *= 0.6
    if data_status.get("stale"):
        penalties.append(f"stale data (last bar {m.get('last_date')})")
        factor *= 0.5
    score = 100 * raw * factor
    if d == 0:
        score = min(score, 45.0)
        penalties.append("no directional agreement (" + ", ".join(votes) + ")")
    # reliability
    rel_pts, rr = 0, []
    if m.get("bars", 0) >= 500:
        rel_pts += 1
    else:
        rr.append(f"short history ({m.get('bars')} bars)")
    if not data_status.get("stale"):
        rel_pts += 1
    else:
        rr.append("stale data")
    if data_status.get("provider", "").startswith(("yahoo", "stooq", "binance", "local")):
        rel_pts += 1
    else:
        rr.append(f"fallback source {data_status.get('provider')}")
    if data_status.get("close_only"):
        rel_pts -= 1
        rr.append("close-only data (no intraday range)")
    if m.get("weekly_trend") == d and d != 0:
        rel_pts += 1
    else:
        rr.append("daily and weekly trends disagree" if d != 0 else "no clear direction")
    if hist and hist.get("validated"):
        rel_pts += 1
    reliability = "High" if rel_pts >= 4 else "Medium" if rel_pts >= 3 else "Low"
    contrib = {k: P["w"][k] * (comp[k] - 0.5) for k in P["w"] if P["w"][k] > 0}
    hi_ = [f"{LABELS[k]} ({comp[k]:.2f})" for k, v in sorted(contrib.items(), key=lambda kv: -kv[1]) if v > 0.01][:3]
    lo_ = [f"{LABELS[k]} ({comp[k]:.2f})" for k, v in sorted(contrib.items(), key=lambda kv: kv[1]) if v < -0.01][:3] + penalties
    return Ranked(a.id, profile, round(score, 2), d, {k: round(v, 4) for k, v in comp.items()}, penalties, reliability, rr, hi_, lo_)


def class_attractiveness(rows: list[dict], top_n: int = 3) -> list[dict]:
    """Which market is most attractive now: mean of the top-N reliable scores per class + breadth."""
    out = []
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["group"], []).append(r)
    for g, rs in by.items():
        good = sorted([r for r in rs if r["reliability"] != "Low"], key=lambda r: -r["score"])
        top = good[:top_n] or sorted(rs, key=lambda r: -r["score"])[:top_n]
        out.append({"group": g, "instruments": len(rs), "top_mean_score": round(float(np.mean([r["score"] for r in top])), 2) if top else 0,
                    "share_score_60plus": round(float(np.mean([r["score"] >= 60 for r in rs])), 3),
                    "bullish_share": round(float(np.mean([r["direction"] == 1 for r in rs])), 3),
                    "bearish_share": round(float(np.mean([r["direction"] == -1 for r in rs])), 3),
                    "leaders": [r["id"] for r in top]})
    return sorted(out, key=lambda x: -x["top_mean_score"])
