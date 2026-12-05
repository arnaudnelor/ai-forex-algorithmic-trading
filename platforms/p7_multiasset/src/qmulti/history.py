"""Backtested evidence per instrument: replays the P3 signal engines on the instrument's daily
history (all but the last 20% = calibration window) and measures outcomes in R after the
instrument's estimated cost. Feeds the ranking's `history` component. Labelled BACKTESTED."""
from __future__ import annotations

import numpy as np
import pandas as pd

from qcore.metrics import wilson_interval
from qcore.models import Direction
from qsignals.engines import DEFAULT_ENGINES
from qsignals.features import build_mtf


def _outcome(c, F: pd.DataFrame, i: int, cost_frac: float, max_hold: int = 20) -> float | None:
    if i + 1 >= len(F):
        return None
    long = c.direction is Direction.BUY
    entry = F["open"].iat[i + 1] * (1 + cost_frac / 2 if long else 1 - cost_frac / 2)
    risk = abs(c.entry - c.stop_loss)
    if risk <= 0:
        return None
    last = min(len(F) - 1, i + max_hold)
    for j in range(i + 1, last + 1):
        hi, lo = F["high"].iat[j], F["low"].iat[j]
        if long:
            if lo <= c.stop_loss:
                return (c.stop_loss - entry) / risk
            if hi >= c.take_profit:
                return (c.take_profit - entry) / risk
        else:
            if hi >= c.stop_loss:
                return (entry - c.stop_loss) / risk
            if lo <= c.take_profit:
                return (entry - c.take_profit) / risk
    px = F["close"].iat[last]
    return ((px - entry) if long else (entry - px)) / risk


def engine_history(df: pd.DataFrame, cost_bps: float, calib_frac: float = 0.8, warmup: int = 260) -> dict:
    if len(df) < warmup + 120:
        return {"n_trades": 0, "note": "insufficient history"}
    F = build_mtf(df[["open", "high", "low", "close"]], "swing")
    end = int(len(F) * calib_frac)
    rs: dict[str, list[float]] = {e.engine_id: [] for e in DEFAULT_ENGINES}
    for i in range(warmup, end):
        for e in DEFAULT_ENGINES:
            c = e.evaluate(F, i, ["W1"])
            if c is not None:
                o = _outcome(c, F, i, cost_bps / 1e4)
                if o is not None:
                    rs[e.engine_id].append(o)
    best, best_lb = None, -9.0
    per = {}
    for k, v in rs.items():
        if len(v) < 5:
            per[k] = {"n_trades": len(v)}
            continue
        a = np.array(v)
        se = a.std(ddof=1) / np.sqrt(len(a))
        lb = float(a.mean() - 1.96 * se)
        wl, _ = wilson_interval(int((a > 0).sum()), len(a))
        per[k] = {"n_trades": len(a), "win_rate": float((a > 0).mean()), "win_rate_ci_low": wl, "expectancy_r": float(a.mean()), "expectancy_r_ci_low": lb}
        if len(a) >= 20 and lb > best_lb:
            best, best_lb = k, lb
    if best is None:
        return {"n_trades": 0, "engines": per, "label": "backtested", "note": "no engine with >= 20 trades"}
    b = per[best]
    return {"best_engine": best, **b, "validated": b["expectancy_r_ci_low"] > 0, "engines": per, "label": "backtested",
            "window": [str(F.index[warmup].date()), str(F.index[end - 1].date())]}
