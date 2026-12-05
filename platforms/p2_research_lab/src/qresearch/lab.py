"""ResearchLab: end-to-end, reproducible strategy study.

study() pipeline (all numbers come from running the code on the supplied data):
  1. chronological IS/OOS split (default 70/30) - OOS is never used to choose anything
  2. grid optimisation on IS by Sharpe -> chosen parameters
  3. IS and OOS backtests with the chosen parameters (OOS run includes warm-up history,
     only post-split bars are scored)
  4. walk-forward analysis (re-optimised per fold)
  5. sensitivity grid on IS -> parameter stability + CSCV PBO; DSR on OOS with N trials
  6. Monte Carlo block bootstrap of OOS returns
  7. robustness: 2x/3x spread, +0.5 pip slippage, 1-bar execution delay, per-year results
  8. regime breakdown, research decision, persistence (DB + JSON + Markdown)
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from qcore.costs import CostModel
from qcore.db import Repository
from qcore.jsonutil import jsonable
from qcore.metrics import deflated_sharpe_ratio, sharpe_ratio
from qcore.models import new_id
from qcore.timeutil import BARS_PER_YEAR

from .report import render_markdown
from .strategies import STRATEGIES
from .validation import (DecisionRules, grid, monte_carlo, pbo_cscv, regime_breakdown, research_decision, robustness,
                         run_strategy, sensitivity, slice_data, walk_forward)

log = logging.getLogger(__name__)


def data_hash(data: dict[str, pd.DataFrame]) -> str:
    h = hashlib.sha256()
    for s in sorted(data):
        d = data[s]
        h.update(s.encode())
        h.update(pd.util.hash_pandas_object(d[["open", "high", "low", "close"]], index=True).values.tobytes())
    return h.hexdigest()[:32]


@dataclass
class StudyConfig:
    timeframe: str = "D1"
    oos_frac: float = 0.30
    warmup: int = 260
    wf_folds: int = 4
    run_walk_forward: bool = True
    mc_sims: int = 1000
    initial_equity: float = 100_000.0
    rules: DecisionRules = field(default_factory=DecisionRules)


class ResearchLab:
    def __init__(self, repo: Repository | None = None, out_dir: str | Path | None = None, cost: CostModel | None = None) -> None:
        self.repo = repo
        self.out_dir = Path(out_dir) if out_dir else None
        self.cost = cost or CostModel()

    def study(self, strategy_id: str, data: dict[str, pd.DataFrame], cfg: StudyConfig = StudyConfig(), data_source: str = "unknown",
              regimes: pd.Series | None = None) -> dict:
        cls = STRATEGIES[strategy_id]
        tf = cfg.timeframe
        if cls.kind == "event" and tf not in cls.spec.timeframes and set(cls.spec.timeframes) <= {"M1", "M5"}:
            return self._refuse(cls, tf, data_source, data)
        if len(data) < cls.min_symbols:
            return self._refuse(cls, tf, data_source, data, f"needs >= {cls.min_symbols} symbols")
        ppy = BARS_PER_YEAR[tf]
        idx = next(iter(data.values())).index
        split = idx[int(len(idx) * (1 - cfg.oos_frac))]
        is_data = slice_data(data, idx[0], idx[idx < split][-1])
        log.info("study %s: IS %s..%s OOS %s..%s", strategy_id, idx[0], split, split, idx[-1])

        # 2. optimise on IS
        sens = sensitivity(cls, is_data, tf, self.cost, cls.default_params, cfg.initial_equity)
        valid = [g for g in sens["grid"] if "sharpe" in g]
        best = dict(cls.default_params)
        if valid:
            top = max(valid, key=lambda g: g["sharpe"])
            best.update(top["params"])
        # 3. IS / OOS
        is_res = run_strategy(cls, best, is_data, tf, self.cost, cfg.initial_equity)
        warm_start = idx[max(0, int(np.searchsorted(idx, split)) - cfg.warmup)]
        oos_full = slice_data(data, warm_start, idx[-1])
        oos_res = run_strategy(cls, best, oos_full, tf, self.cost, cfg.initial_equity)
        oos_ret = oos_res.returns.loc[split:]
        oos_eq = cfg.initial_equity * (1 + oos_ret).cumprod()
        from qcore.metrics import performance_report

        oos_trades = [t for t in oos_res.trades if pd.Timestamp(t.opened_at) >= split]
        oos_rep = performance_report(oos_eq, ppy, oos_trades, sum(t.costs for t in oos_trades)).to_dict()
        # 4. walk-forward
        wf = None
        if cfg.run_walk_forward:
            try:
                w = walk_forward(cls, data, tf, self.cost, cfg.wf_folds, warmup=cfg.warmup, initial_equity=cfg.initial_equity)
                wf = {"folds": w.folds, "oos": w.oos_report, "pct_positive_folds": w.pct_positive_folds, "param_stability": w.param_stability}
            except Exception as exc:
                wf = {"error": str(exc)}
        # 5. overfitting
        pbo = pbo_cscv(sens["returns_matrix"].iloc[cfg.warmup:], 10) if len(sens["returns_matrix"].columns) > 1 else {"pbo": None}
        trial_sr = [g["sharpe"] / np.sqrt(ppy) for g in valid] if valid else None
        dsr = deflated_sharpe_ratio(oos_ret.to_numpy(), max(1, len(valid)), trial_sr) if len(oos_ret) > 30 else None
        # 6./7. Monte Carlo & robustness
        mc = monte_carlo(oos_ret, cfg.mc_sims, block=10 if tf in ("D1", "W1") else 60)
        rob = robustness(cls, best, data, tf, self.cost, cfg.initial_equity)
        # 8. regimes
        reg = None
        if regimes is not None:
            full = run_strategy(cls, best, data, tf, self.cost, cfg.initial_equity)
            reg = regime_breakdown(full.returns, regimes, ppy)

        summary = {
            "run_id": new_id("bt"),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "strategy_id": strategy_id,
            "kind": cls.kind,
            "spec": cls.spec.to_dict(),
            "params": best,
            "symbols": sorted(data),
            "timeframe": tf,
            "data_source": data_source,
            "data_hash": data_hash(data),
            "period": {"start": str(idx[0]), "split": str(split), "end": str(idx[-1])},
            "cost_model": {k: v for k, v in self.cost.__dict__.items()},
            "assumed_spread": bool(getattr(oos_res, "assumed_spread", False)),
            "in_sample": is_res.report.to_dict(),
            "out_of_sample": oos_rep,
            "walk_forward": wf,
            "sensitivity": {k: v for k, v in sens.items() if k != "returns_matrix"},
            "overfitting": {"pbo": pbo.get("pbo"), "pbo_detail": pbo, "dsr": dsr, "n_trials": len(valid)},
            "monte_carlo": mc,
            "robustness": rob,
            "regimes": reg,
            "notes": self._notes(cls, oos_res),
        }
        decision, reasons = research_decision(summary, cfg.rules)
        summary["decision"], summary["decision_reasons"] = decision, reasons
        summary = jsonable(summary)
        self._persist(summary)
        return summary

    def _notes(self, cls, res) -> list[str]:
        notes = []
        if getattr(res, "assumed_spread", False):
            notes.append("Spreads are ASSUMED (source has no bid/ask). Re-run on bid/ask data before relying on cost-sensitive results.")
        if cls.strategy_id == "vwap_reversion":
            notes.append("Spot FX has no consolidated volume; without tick volume this runs as a TWAP proxy.")
        if cls.strategy_id == "dual_momentum":
            notes.append("Carry/swap not modelled; FX momentum returns are materially affected by carry.")
        if getattr(res, "rejected", None):
            notes.append(f"Orders rejected by engine constraints: {res.rejected}")
        return notes

    def _refuse(self, cls, tf, src, data, why: str | None = None) -> dict:
        s = {"strategy_id": cls.strategy_id, "timeframe": tf, "data_source": src, "symbols": sorted(data),
             "decision": "NOT_RUN", "decision_reasons": [why or f"{cls.strategy_id} requires {cls.spec.timeframes} data; got {tf}. "
                                                         "Download intraday bid/ask data (qmarket dukascopy) to research it."],
             "spec": cls.spec.to_dict()}
        return s

    def _persist(self, s: dict) -> None:
        if self.repo is not None:
            self.repo.save_backtest_run(dict(
                run_id=s["run_id"], created_at=datetime.fromisoformat(s["created_at"]), strategy_id=s["strategy_id"], params=s["params"],
                symbols=s["symbols"], timeframe=s["timeframe"], data_source=s["data_source"], data_hash=s["data_hash"],
                cost_model=s["cost_model"], in_sample=s["in_sample"], out_of_sample=s["out_of_sample"], walk_forward=s["walk_forward"],
                robustness={"robustness": s["robustness"], "monte_carlo": s["monte_carlo"], "overfitting": s["overfitting"], "regimes": s["regimes"]},
                decision=s["decision"], decision_reasons=s["decision_reasons"]))
        if self.out_dir is not None:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            (self.out_dir / f"{s['strategy_id']}.json").write_text(json.dumps(s, indent=2, default=str))
            (self.out_dir / f"{s['strategy_id']}.md").write_text(render_markdown(s))


def compare(studies: list[dict]) -> pd.DataFrame:
    rows = []
    for s in studies:
        if s.get("decision") == "NOT_RUN":
            rows.append({"strategy": s["strategy_id"], "decision": "NOT_RUN"})
            continue
        o, i, r = s["out_of_sample"], s["in_sample"], s["robustness"]
        rows.append({
            "strategy": s["strategy_id"], "decision": s["decision"],
            "is_sharpe": i["sharpe"], "oos_sharpe": o["sharpe"], "oos_return": o["total_return"], "oos_max_dd": o["max_drawdown"],
            "oos_trades": o["n_trades"], "oos_win_rate": o["win_rate"], "oos_profit_factor": o["profit_factor"],
            "wf_pos_folds": (s.get("walk_forward") or {}).get("pct_positive_folds"),
            "pbo": s["overfitting"]["pbo"], "dsr": s["overfitting"]["dsr"],
            "sharpe_spread_x2": r.get("spread_x2", {}).get("sharpe"), "param_stability": s["sensitivity"]["stability"],
        })
    return pd.DataFrame(rows).set_index("strategy")
