"""Signal outcome evaluation and engine calibration (validated statistics for ranking).

evaluate_outcome: what would have happened to a signal - entry at the NEXT bar's open at
bid/ask, then SL/TP on subsequent bars (pessimistic same-bar rule), expiry -> exit at close.
calibrate: replay engines over history (causal features), evaluate every candidate,
aggregate per engine / symbol / regime -> rows for the `strategy_stats` table.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from qcore.instruments import REGISTRY
from qcore.metrics import wilson_interval
from qcore.models import Direction

from .engines import Candidate, SignalEngineBase


@dataclass
class Outcome:
    result: str  # TP | SL | EXPIRED | NO_DATA
    r: float
    bars: int


def evaluate_outcome(c: Candidate, symbol: str, F: pd.DataFrame, i: int, spread_pips: float, max_hold: int) -> Outcome:
    inst = REGISTRY.get(symbol)
    half = inst.from_pips(spread_pips) / 2
    if i + 1 >= len(F):
        return Outcome("NO_DATA", 0.0, 0)
    long = c.direction is Direction.BUY
    entry = F["open"].iat[i + 1] + (half if long else -half)
    risk = abs(c.entry - c.stop_loss)
    if risk <= 0:
        return Outcome("NO_DATA", 0.0, 0)
    sl, tp = c.stop_loss, c.take_profit
    last = min(len(F) - 1, i + max_hold)
    for j in range(i + 1, last + 1):
        hi, lo = F["high"].iat[j], F["low"].iat[j]
        if long:
            if lo - half <= sl:
                return Outcome("SL", (sl - entry) / risk, j - i)
            if hi - half >= tp:
                return Outcome("TP", (tp - entry) / risk, j - i)
        else:
            if hi + half >= sl:
                return Outcome("SL", (entry - sl) / risk, j - i)
            if lo + half <= tp:
                return Outcome("TP", (entry - tp) / risk, j - i)
    px = F["close"].iat[last] - half if long else F["close"].iat[last] + half
    return Outcome("EXPIRED", ((px - entry) if long else (entry - px)) / risk, last - i)


def summarise(rs: list[float]) -> dict:
    if not rs:
        return {"n_trades": 0}
    a = np.array(rs)
    wins = int((a > 0).sum())
    lo, hi = wilson_interval(wins, len(a))
    se = a.std(ddof=1) / np.sqrt(len(a)) if len(a) > 1 else np.nan
    gw, gl = a[a > 0].sum(), -a[a <= 0].sum()
    return {"n_trades": len(a), "win_rate": wins / len(a), "win_rate_ci_low": lo, "win_rate_ci_high": hi,
            "expectancy_r": float(a.mean()), "expectancy_r_ci_low": float(a.mean() - 1.96 * se) if se == se else None,
            "profit_factor": float(gw / gl) if gl > 0 else None}


def calibrate(engines: list[SignalEngineBase], symbol: str, F: pd.DataFrame, htfs: list[str], start: int, end: int,
              spread_pips: float, max_hold: int, notrade=None, timeframe: str = "D1") -> dict:
    """Per-engine statistics on bars [start, end). Also evaluates a CONSENSUS meta-engine
    (>= 2 engines agree on direction) to test whether combining signals helps."""
    per: dict[str, list[float]] = {e.engine_id: [] for e in engines}
    by_regime: dict[str, dict[str, list[float]]] = {e.engine_id: {} for e in engines}
    consensus: list[float] = []
    for i in range(start, min(end, len(F) - 1)):
        if notrade is not None and notrade.check(symbol, F, i, None, timeframe, spread_pips).blocked:
            continue
        cands = [c for c in (e.evaluate(F, i, htfs) for e in engines) if c is not None]
        reg = F["regime"].iat[i]
        for c in cands:
            o = evaluate_outcome(c, symbol, F, i, spread_pips, max_hold)
            if o.result == "NO_DATA":
                continue
            per[c.engine_id].append(o.r)
            by_regime[c.engine_id].setdefault(reg, []).append(o.r)
        dirs = [c.direction for c in cands]
        for d in (Direction.BUY, Direction.SELL):
            agree = [c for c in cands if c.direction is d]
            if len(agree) >= 2 and len(set(dirs)) == 1:
                best = max(agree, key=lambda c: c.strength)
                o = evaluate_outcome(best, symbol, F, i, spread_pips, max_hold)
                if o.result != "NO_DATA":
                    consensus.append(o.r)
    out = {eid: summarise(rs) | {"by_regime": {k: summarise(v) for k, v in by_regime[eid].items()}} for eid, rs in per.items()}
    out["consensus_2plus"] = summarise(consensus) | {"by_regime": {}}
    return out


def stats_rows(calib: dict, symbol: str, timeframe: str, min_trades: int = 30) -> list[dict]:
    from qcore.models import utcnow

    rows = []
    for eid, s in calib.items():
        if s.get("n_trades", 0) == 0:
            continue
        validated = s["n_trades"] >= min_trades and (s.get("expectancy_r_ci_low") or -1) > 0
        rows.append(dict(strategy_id=eid, symbol=symbol, timeframe=timeframe, updated_at=utcnow(), n_trades=s["n_trades"],
                         win_rate=s["win_rate"], win_rate_ci_low=s["win_rate_ci_low"], expectancy_r=s["expectancy_r"],
                         profit_factor=s.get("profit_factor"), sharpe_oos=None, validated=validated, by_regime=s.get("by_regime", {})))
    return rows
