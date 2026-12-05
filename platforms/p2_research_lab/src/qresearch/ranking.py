"""Strategy Ranking Engine (module B): ranks studied strategies on validated, risk-adjusted,
cost-robust OUT-OF-SAMPLE evidence - never on in-sample return."""
from __future__ import annotations

import numpy as np
import pandas as pd


def rank_strategies(studies: list[dict]) -> pd.DataFrame:
    rows = []
    for s in studies:
        if s.get("decision") == "NOT_RUN":
            continue
        o = s["out_of_sample"]
        rob = s["robustness"]
        wf = s.get("walk_forward") or {}
        base_sh = rob.get("base", {}).get("sharpe") or 0.0
        x2 = rob.get("spread_x2", {}).get("sharpe")
        cost_sens = (base_sh - x2) if x2 is not None else None
        regs = s.get("regimes") or {}
        reg_sh = {k: v.get("sharpe") for k, v in regs.items() if v.get("sharpe") is not None}
        best_reg = max(reg_sh, key=reg_sh.get) if reg_sh else None
        worst_reg = min(reg_sh, key=reg_sh.get) if reg_sh else None
        stability = np.nanmean([s["sensitivity"].get("stability") or 0, wf.get("param_stability") or 0, rob.get("pct_positive_years") or 0])
        pbo = s["overfitting"].get("pbo")
        dsr = s["overfitting"].get("dsr")
        # composite: OOS Sharpe, penalised for overfitting & cost fragility, rewarded for stability
        score = (o.get("sharpe") or 0) + 0.5 * stability - (pbo if pbo is not None else 0.5) - 0.5 * max(0.0, cost_sens or 0) + 0.5 * ((dsr or 0) - 0.5)
        rows.append({
            "strategy": s["strategy_id"], "decision": s["decision"], "score": round(score, 3),
            "oos_sharpe": o.get("sharpe"), "oos_sortino": o.get("sortino"), "oos_max_dd": o.get("max_drawdown"),
            "wf_sharpe": (wf.get("oos") or {}).get("sharpe"), "stability": round(float(stability), 3), "pbo": pbo, "dsr": dsr,
            "cost_sensitivity_sharpe_drop_2x": cost_sens, "best_regime": best_reg, "worst_regime": worst_reg,
        })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.sort_values("score", ascending=False).reset_index(drop=True).rename_axis("rank").rename(index=lambda i: i + 1)
