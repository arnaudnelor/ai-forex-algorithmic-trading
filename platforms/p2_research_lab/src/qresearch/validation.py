"""Research validation: IS/OOS split, walk-forward, Monte Carlo, sensitivity, robustness,
overfitting (DSR, PBO via CSCV), regime breakdown and the final research decision."""
from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from qcore.costs import CostModel
from qcore.metrics import deflated_sharpe_ratio, max_drawdown, performance_report, sharpe_ratio
from qcore.timeutil import BARS_PER_YEAR

from .engine_event import EventBacktester
from .engine_portfolio import run_portfolio


# ------------------------------------------------------------------ running any strategy
def run_strategy(strategy_cls, params: dict, data: dict[str, pd.DataFrame], timeframe: str, cost: CostModel,
                 initial_equity: float = 100_000.0, execution_delay: int = 0, fx_mids=None):
    strat = strategy_cls(**params) if strategy_cls.kind == "portfolio" else strategy_cls(timeframe=timeframe, **params)
    if strategy_cls.kind == "portfolio":
        strat.timeframe = timeframe
        w = strat.target_weights({s: d.copy() for s, d in data.items()})
        return run_portfolio(data, w, timeframe, cost, initial_equity, strategy_id=strategy_cls.strategy_id,
                             execution_delay=execution_delay, fx_mids=fx_mids)
    if execution_delay:
        raise NotImplementedError("execution delay test is implemented for portfolio strategies")
    return EventBacktester(cost, initial_equity, fx_mids=fx_mids).run(strat, {s: d.copy() for s, d in data.items()})


def slice_data(data: dict[str, pd.DataFrame], start, end) -> dict[str, pd.DataFrame]:
    return {s: d.loc[start:end] for s, d in data.items()}


def grid(param_grid: dict[str, list], base: dict) -> list[dict]:
    keys = list(param_grid)
    out = []
    for combo in itertools.product(*(param_grid[k] for k in keys)):
        p = dict(base)
        p.update(dict(zip(keys, combo)))
        # skip incoherent combos (fast >= slow, exit >= entry ...)
        if "fast" in p and "slow" in p and p["fast"] >= p["slow"]:
            continue
        if "exit_n" in p and "entry_n" in p and p["exit_n"] >= p["entry_n"]:
            continue
        out.append(p)
    return out


# ------------------------------------------------------------------ walk-forward
@dataclass
class WalkForwardResult:
    folds: list[dict]
    oos_equity: pd.Series
    oos_report: dict
    pct_positive_folds: float
    param_stability: float  # share of folds choosing the modal parameter set


def walk_forward(strategy_cls, data, timeframe, cost, n_folds: int = 5, train_frac: float = 0.6, warmup: int = 260,
                 objective: str = "sharpe", initial_equity: float = 100_000.0) -> WalkForwardResult:
    """Rolling walk-forward: optimise on the train window (grid search), evaluate the chosen
    parameters on the following unseen test window, stitch OOS returns."""
    idx = next(iter(data.values())).index
    n = len(idx)
    usable = n - warmup
    test_len = int(usable * (1 - train_frac) / n_folds)
    train_len = int(usable * train_frac)
    if test_len < 20:
        raise ValueError("not enough data for walk-forward")
    folds, oos_rets, chosen = [], [], []
    params_list = grid(strategy_cls.param_grid, strategy_cls.default_params)
    for f in range(n_folds):
        tr_start = f * test_len
        tr_end = tr_start + warmup + train_len
        te_end = min(n, tr_end + test_len)
        if tr_end >= n:
            break
        train = slice_data(data, idx[tr_start], idx[tr_end - 1])
        best, best_val = None, -np.inf
        for p in params_list:
            try:
                res = run_strategy(strategy_cls, p, train, timeframe, cost, initial_equity)
            except Exception:
                continue
            r = res.returns.iloc[warmup:]
            val = sharpe_ratio(r, BARS_PER_YEAR[timeframe]) if objective == "sharpe" else float(res.equity.iloc[-1])
            if val > best_val:
                best, best_val = p, val
        if best is None:
            continue
        # test: include warmup history so indicators are formed, but score only the unseen window
        test_full = slice_data(data, idx[max(0, tr_end - warmup)], idx[te_end - 1])
        res = run_strategy(strategy_cls, best, test_full, timeframe, cost, initial_equity)
        r = res.returns.loc[idx[tr_end]:]
        oos_rets.append(r)
        chosen.append(tuple(sorted(best.items())))
        folds.append({"fold": f, "train": [str(idx[tr_start]), str(idx[tr_end - 1])], "test": [str(idx[tr_end]), str(idx[te_end - 1])],
                      "params": best, "train_sharpe": round(best_val, 3),
                      "test_sharpe": round(sharpe_ratio(r, BARS_PER_YEAR[timeframe]), 3), "test_return": float((1 + r).prod() - 1)})
    if not oos_rets:
        raise ValueError("walk-forward produced no folds")
    rets = pd.concat(oos_rets)
    rets = rets[~rets.index.duplicated()]
    eq = initial_equity * (1 + rets).cumprod()
    rep = performance_report(eq, BARS_PER_YEAR[timeframe]).to_dict()
    modal = max(set(chosen), key=chosen.count)
    return WalkForwardResult(folds, eq, rep, float(np.mean([fd["test_return"] > 0 for fd in folds])), chosen.count(modal) / len(chosen))


# ------------------------------------------------------------------ Monte Carlo
def monte_carlo(returns: pd.Series, n_sims: int = 2000, block: int = 10, seed: int = 7, ruin_dd: float = -0.30) -> dict:
    """Stationary block bootstrap of per-bar returns (keeps short-range autocorrelation and
    volatility clustering). Reports the distribution of final return and max drawdown."""
    r = returns.dropna().to_numpy()
    n = len(r)
    if n < block * 3:
        return {"error": "insufficient data"}
    rng = np.random.default_rng(seed)
    finals, mdds = np.empty(n_sims), np.empty(n_sims)
    for k in range(n_sims):
        out = np.empty(n)
        pos = 0
        while pos < n:
            st = rng.integers(0, n)
            ln = min(rng.geometric(1 / block), n - pos)
            seg = np.take(r, np.arange(st, st + ln), mode="wrap")
            out[pos : pos + ln] = seg
            pos += ln
        eq = np.cumprod(1 + out)
        finals[k] = eq[-1] - 1
        peak = np.maximum.accumulate(eq)
        mdds[k] = (eq / peak - 1).min()
    q = lambda a, p: float(np.quantile(a, p))
    return {
        "n_sims": n_sims, "block": block,
        "final_return": {"p05": q(finals, 0.05), "p50": q(finals, 0.5), "p95": q(finals, 0.95)},
        "max_drawdown": {"p05": q(mdds, 0.05), "p50": q(mdds, 0.5), "p95": q(mdds, 0.95)},
        "prob_loss": float((finals < 0).mean()),
        f"prob_drawdown_worse_than_{int(abs(ruin_dd) * 100)}pct": float((mdds < ruin_dd).mean()),
    }


# ------------------------------------------------------------------ overfitting
def pbo_cscv(returns_matrix: pd.DataFrame, n_splits: int = 10) -> dict:
    """Probability of Backtest Overfitting (Bailey, Borwein, Lopez de Prado, Zhu 2014) via
    Combinatorially Symmetric Cross-Validation. Columns = configurations tried."""
    M = returns_matrix.dropna(how="all").fillna(0.0).to_numpy()
    T, N = M.shape
    if N < 2 or T < n_splits * 5:
        return {"pbo": None, "note": "need >= 2 configurations and enough data"}
    n_splits -= n_splits % 2
    blocks = np.array_split(np.arange(T), n_splits)
    logits = []
    for combo in itertools.combinations(range(n_splits), n_splits // 2):
        is_idx = np.concatenate([blocks[i] for i in combo])
        os_idx = np.concatenate([blocks[i] for i in range(n_splits) if i not in combo])
        sr = lambda X: X.mean(0) / np.where(X.std(0, ddof=1) == 0, np.nan, X.std(0, ddof=1))
        is_sr, os_sr = sr(M[is_idx]), sr(M[os_idx])
        best = int(np.nanargmax(is_sr))
        rank = (np.argsort(np.argsort(np.nan_to_num(os_sr, nan=-np.inf)))[best] + 1) / (N + 1)
        logits.append(math.log(rank / (1 - rank)))
    logits = np.array(logits)
    return {"pbo": float((logits <= 0).mean()), "n_combinations": len(logits), "median_logit": float(np.median(logits))}


def sensitivity(strategy_cls, data, timeframe, cost, best: dict, initial_equity=100_000.0) -> dict:
    """Sharpe across the full parameter grid; stability = share of configs with Sharpe >= 50% of best."""
    rows = []
    rets = {}
    for p in grid(strategy_cls.param_grid, strategy_cls.default_params):
        try:
            res = run_strategy(strategy_cls, p, data, timeframe, cost, initial_equity)
        except Exception as exc:
            rows.append({"params": p, "error": str(exc)})
            continue
        sh = res.report.sharpe
        key = ",".join(f"{k}={p[k]}" for k in strategy_cls.param_grid)
        rets[key] = res.returns
        rows.append({"params": {k: p[k] for k in strategy_cls.param_grid}, "sharpe": round(sh, 3),
                     "total_return": round(res.report.total_return, 4), "max_dd": round(res.report.max_drawdown, 4), "trades": res.report.n_trades})
    valid = [r for r in rows if "sharpe" in r]
    best_sh = max((r["sharpe"] for r in valid), default=0)
    stab = float(np.mean([r["sharpe"] >= 0.5 * best_sh for r in valid])) if valid and best_sh > 0 else 0.0
    return {"grid": rows, "n_configs": len(valid), "best_sharpe": best_sh, "stability": stab,
            "returns_matrix": pd.DataFrame(rets)}


def robustness(strategy_cls, params, data, timeframe, cost: CostModel, initial_equity=100_000.0) -> dict:
    out = {}
    base = run_strategy(strategy_cls, params, data, timeframe, cost, initial_equity)
    out["base"] = {"sharpe": base.report.sharpe, "total_return": base.report.total_return}
    for m in (2.0, 3.0):
        c2 = CostModel(**{**cost.__dict__, "spread_multiplier": cost.spread_multiplier * m})
        r = run_strategy(strategy_cls, params, data, timeframe, c2, initial_equity)
        out[f"spread_x{int(m)}"] = {"sharpe": r.report.sharpe, "total_return": r.report.total_return}
    c3 = CostModel(**{**cost.__dict__, "slippage_pips": cost.slippage_pips + 0.5})
    r = run_strategy(strategy_cls, params, data, timeframe, c3, initial_equity)
    out["slippage_plus_0.5pip"] = {"sharpe": r.report.sharpe, "total_return": r.report.total_return}
    if strategy_cls.kind == "portfolio":
        r = run_strategy(strategy_cls, params, data, timeframe, cost, initial_equity, execution_delay=1)
        out["execution_delay_1bar"] = {"sharpe": r.report.sharpe, "total_return": r.report.total_return}
    yearly = base.returns.groupby(base.returns.index.year).apply(lambda x: float((1 + x).prod() - 1))
    out["by_year"] = {str(k): round(v, 4) for k, v in yearly.items()}
    out["pct_positive_years"] = float((yearly > 0).mean()) if len(yearly) else None
    return out


def regime_breakdown(returns: pd.Series, regimes: pd.Series, periods_per_year: float) -> dict:
    j = pd.concat([returns, regimes.reindex(returns.index).ffill()], axis=1, keys=["r", "reg"]).dropna()
    out = {}
    for reg, g in j.groupby("reg"):
        out[reg] = {"bars": int(len(g)), "mean_bar_return_bp": float(g["r"].mean() * 1e4),
                    "sharpe": round(sharpe_ratio(g["r"], periods_per_year), 3) if len(g) > 10 else None}
    return out


# ------------------------------------------------------------------ decision
@dataclass
class DecisionRules:
    min_oos_sharpe: float = 0.5
    min_wf_positive_folds: float = 0.6
    max_pbo: float = 0.5
    min_dsr: float = 0.90
    min_trades: int = 30
    must_survive_spread_x2: bool = True
    max_mc_p05_drawdown: float = -0.35
    suspicious_sharpe: float = 2.5  # 'too good to be true' guard


def research_decision(summary: dict, rules: DecisionRules = DecisionRules()) -> tuple[str, list[str]]:
    """Returns (decision, reasons). Decisions:
    REJECT | INCONCLUSIVE | CANDIDATE_FOR_PAPER_TRADING. Nothing is ever approved for live
    trading by research alone - live requires paper-trading evidence + human authorisation."""
    reasons, fails = [], 0
    oos = summary.get("out_of_sample", {}) or {}
    wf = summary.get("walk_forward", {}) or {}
    rob = summary.get("robustness", {}) or {}

    def check(cond: bool | None, ok: str, bad: str, hard: bool = True) -> None:
        nonlocal fails
        if cond is None:
            reasons.append(f"UNKNOWN: {bad}")
            fails += 1
        elif cond:
            reasons.append(f"PASS: {ok}")
        else:
            reasons.append(f"FAIL: {bad}")
            fails += 1 if hard else 0

    sh = oos.get("sharpe")
    check(sh is not None and sh >= rules.min_oos_sharpe, f"OOS Sharpe {sh:.2f} >= {rules.min_oos_sharpe}" if sh is not None else "",
          f"OOS Sharpe {sh if sh is None else round(sh, 2)} < {rules.min_oos_sharpe}")
    nt = oos.get("n_trades") or 0
    check(nt >= rules.min_trades, f"{nt} OOS trades", f"only {nt} OOS trades (< {rules.min_trades}): statistically meaningless")
    if wf:
        pf = wf.get("pct_positive_folds")
        check(pf is not None and pf >= rules.min_wf_positive_folds, f"{pf:.0%} positive WF folds" if pf is not None else "", f"walk-forward positive folds {pf}")
    pbo = (summary.get("overfitting") or {}).get("pbo")
    check(None if pbo is None else pbo <= rules.max_pbo, f"PBO {pbo}", f"PBO {pbo} > {rules.max_pbo} (selection likely overfit)" if pbo is not None else "PBO not computable")
    dsr = (summary.get("overfitting") or {}).get("dsr")
    check(None if dsr is None else dsr >= rules.min_dsr, f"DSR {dsr:.2f}" if dsr is not None else "", f"DSR {dsr} < {rules.min_dsr}" if dsr is not None else "DSR not computable")
    if rules.must_survive_spread_x2 and "spread_x2" in rob:
        s2 = rob["spread_x2"]["sharpe"]
        check(s2 > 0, f"survives 2x spread (Sharpe {s2:.2f})", f"edge disappears at 2x spread (Sharpe {s2:.2f})")
    mc = (summary.get("monte_carlo") or {}).get("max_drawdown", {})
    if mc:
        check(mc["p05"] >= rules.max_mc_p05_drawdown, f"MC 5th pct drawdown {mc['p05']:.1%}", f"MC 5th pct drawdown {mc['p05']:.1%} worse than {rules.max_mc_p05_drawdown:.0%}")
    if sh is not None and sh > rules.suspicious_sharpe:
        reasons.append(f"SUSPICIOUS: OOS Sharpe {sh:.2f} > {rules.suspicious_sharpe} is implausible for this data; check for look-ahead / data artifacts")
        fails += 1
    if summary.get("assumed_spread"):
        reasons.append("CAVEAT: costs use ASSUMED spreads (no bid/ask in data)")
    if fails == 0:
        return "CANDIDATE_FOR_PAPER_TRADING", reasons
    hard_neg = (sh is not None and sh < 0) or (pbo is not None and pbo > 0.7)
    return ("REJECT" if hard_neg or fails >= 3 else "INCONCLUSIVE"), reasons
