"""OPPORTUNITY DISCOVERY: concrete, rule-based trade plans with hypothetical scenarios.

Every number is HYPOTHETICAL and derived from stated rules - not a forecast and not a promise.
Labels used in the output:
  historical   - what the market did (returns, volatility)
  backtested   - how the signal rules performed on past data (qsignals engines, OOS-style split)
  hypothetical - what the P&L WOULD be if a stated scenario happened (scenarios below)
"""
from __future__ import annotations

from .ranking import PROFILES


def build_plan(a, m: dict, direction: int, profile: str, capital: float = 100_000.0, risk_pct: float = 1.0) -> dict | None:
    if direction == 0 or not m.get("price"):
        return None
    P = PROFILES[profile]
    px = m["price"]
    atr_abs = (m.get("h1_atr_pct") or 0) * px if P["atr_key"] == "h1" else (m.get("atr14") or 0)
    if not atr_abs or atr_abs <= 0:
        return None
    # entry zone: around price, skewed toward the EMA20 pullback side for trend entries
    lo, hi = (px - 0.5 * atr_abs, px + 0.1 * atr_abs) if direction > 0 else (px - 0.1 * atr_abs, px + 0.5 * atr_abs)
    entry = px
    stop = entry - direction * P["stop_atr"] * atr_abs
    swing = m.get("swing_low_20") if direction > 0 else m.get("swing_high_20")
    stop_basis = f"{P['stop_atr']} x ATR"
    if P["atr_key"] == "d1" and swing:
        cand = swing - direction * 0.25 * atr_abs  # beyond the 20-day swing
        dist = abs(entry - cand)
        if 1.0 * atr_abs <= dist <= 3.5 * atr_abs and (cand < entry if direction > 0 else cand > entry):
            stop, stop_basis = cand, "beyond the 20-day swing " + ("low" if direction > 0 else "high")
    risk_per_unit = abs(entry - stop)
    target = entry + direction * P["target_r"] * risk_per_unit
    ext = m.get("high_252") if direction > 0 else m.get("low_252")
    target_note = f"{P['target_r']}R"
    if ext and P["atr_key"] == "d1" and ((direction > 0 and entry < ext < target) or (direction < 0 and target < ext < entry)):
        if abs(ext - entry) / risk_per_unit >= 1.2:
            target, target_note = ext, "52-week extreme (resistance/support)"
    rr = abs(target - entry) / risk_per_unit
    cost_frac = a.cost_bps / 1e4
    risk_amt = capital * risk_pct / 100
    notional = risk_amt / (risk_per_unit / entry)
    cost_amt = notional * cost_frac
    cost_r = cost_amt / risk_amt

    def scen(name: str, r_mult: float, desc: str) -> dict:
        pnl = r_mult * risk_amt - cost_amt
        return {"scenario": name, "assumption": desc, "pnl": round(pnl, 2), "pnl_pct_capital": round(pnl / capital * 100, 3),
                "label": "hypothetical"}

    return {
        "direction": "Bullish" if direction > 0 else "Bearish",
        "entry": entry, "entry_zone": [lo, hi], "stop": stop, "stop_basis": stop_basis, "target": target, "target_basis": target_note,
        "risk_reward": round(rr, 2), "holding_period": P["hold"],
        "position_notional": round(notional, 2), "risk_amount": round(risk_amt, 2),
        "estimated_costs": round(cost_amt, 2), "costs_in_R": round(cost_r, 3), "cost_bps_assumed": a.cost_bps,
        "scenarios": [
            scen("Conservative", -1.0, f"price reaches the stop ({stop_basis}); loss = 1R plus costs; slippage beyond the stop not included"),
            scen("Base case", 1.0 if rr >= 1 else rr, "partial follow-through: exit at +1R (or at the target if closer)"),
            scen("Optimistic", rr, f"target reached ({target_note})"),
        ],
        "invalidation": [
            f"daily close {'below' if direction > 0 else 'above'} {stop:.6g} (stop level)",
            f"EMA20 crosses {'below' if direction > 0 else 'above'} EMA50 (trend failure)",
            "volatility regime turns VOLATILE (risk of gap through stop)",
            f"holding period exceeded ({P['hold']}) without progress",
        ],
        "assumptions": f"capital {capital:,.0f}, risk {risk_pct}% per trade, round-trip cost {a.cost_bps} bps (estimate), "
                       "entry at the last close; scenarios are illustrative outcomes, not probabilities",
    }


def main_risks(a, m: dict) -> list[str]:
    r = []
    if (m.get("vol_percentile") or 0) > 0.85:
        r.append("volatility in the top 15% of its 2-year range")
    if a.asset_class == "index":
        r.append("cash index - requires a futures/CFD/ETF proxy; basis and hours differ")
    if a.asset_class in ("commodity", "futures"):
        r.append("futures roll and contract expiry (see Futures terminal)")
    if a.asset_class == "stock":
        r.append("single-stock event risk (earnings, guidance) - not modelled")
    if a.asset_class == "crypto":
        r.append("24/7 trading, weekend gaps and exchange-specific prices")
    if (m.get("drawdown_now") or 0) < -0.2:
        r.append(f"in a {abs(m['drawdown_now']):.0%} drawdown from its 52-week high")
    if a.asset_class == "forex":
        r.append("central-bank / macro event risk; check the economic calendar")
    return r
