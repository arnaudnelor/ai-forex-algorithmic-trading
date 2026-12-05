"""Markdown research report generated from a study summary (no hand-written numbers)."""
from __future__ import annotations


def _f(v, pct: bool = False, nd: int = 2) -> str:
    if v is None:
        return "n/a"
    try:
        return f"{v:.{nd}%}" if pct else f"{v:.{nd}f}"
    except (TypeError, ValueError):
        return str(v)


def render_markdown(s: dict) -> str:
    spec = s["spec"]
    o, i = s["out_of_sample"], s["in_sample"]
    lines = [
        f"# Strategy research report - {spec['name']} (`{s['strategy_id']}`)",
        "",
        f"**Decision: {s['decision']}**  ",
        f"Run `{s['run_id']}` - {s['created_at']} - data `{s['data_source']}` hash `{s['data_hash']}` - timeframe {s['timeframe']}  ",
        f"Symbols: {', '.join(s['symbols'])}  ",
        f"Period: {s['period']['start']} -> split {s['period']['split']} -> {s['period']['end']}",
        "",
        "> Backtest results are historical simulations under stated cost assumptions. They are not a forecast and do not",
        "> approve live trading. Live trading requires paper-trading evidence, risk sign-off and explicit human authorisation.",
        "",
        "## Hypothesis", spec["hypothesis"], "",
        "## Mathematical formulation", f"`{spec['formulation']}`", "",
        "## Rules",
        f"- **Entry:** {spec['entry']}", f"- **Exit:** {spec['exit']}", f"- **Stop-loss:** {spec['stop_loss']}",
        f"- **Position sizing:** {spec['position_sizing']}", f"- **Transaction costs:** {spec['cost_assumptions']}",
        f"- **Data requirements:** {spec['data_requirements']}", "",
        f"Chosen parameters (optimised on in-sample only): `{s['params']}`", "",
        "## Results", "",
        "| Metric | In-sample | Out-of-sample |", "|---|---|---|",
    ]
    for k, lab, pct in [("total_return", "Total return", True), ("cagr", "CAGR", True), ("annual_volatility", "Volatility (ann.)", True),
                        ("sharpe", "Sharpe", False), ("sortino", "Sortino", False), ("max_drawdown", "Max drawdown", True),
                        ("profit_factor", "Profit factor", False), ("win_rate", "Win rate", True), ("expectancy", "Expectancy / trade", False),
                        ("avg_win", "Avg win", False), ("avg_loss", "Avg loss", False), ("n_trades", "Trades", False),
                        ("turnover", "Turnover (x equity / yr)", False), ("total_costs", "Transaction costs", False)]:
        lines.append(f"| {lab} | {_f(i.get(k), pct)} | {_f(o.get(k), pct)} |")
    wf = s.get("walk_forward") or {}
    lines += ["", "## Walk-forward analysis"]
    if "error" in wf:
        lines.append(f"Not available: {wf['error']}")
    elif wf:
        lines += [f"Positive OOS folds: {_f(wf['pct_positive_folds'], True)} - parameter stability: {_f(wf['param_stability'], True)} - "
                  f"stitched OOS Sharpe {_f(wf['oos']['sharpe'])}, return {_f(wf['oos']['total_return'], True)}", "",
                  "| Fold | Test window | Params | Train Sharpe | Test Sharpe | Test return |", "|---|---|---|---|---|---|"]
        for fd in wf["folds"]:
            lines.append(f"| {fd['fold']} | {fd['test'][0][:10]} -> {fd['test'][1][:10]} | `{fd['params']}` | {fd['train_sharpe']} | {fd['test_sharpe']} | {_f(fd['test_return'], True)} |")
    ov = s["overfitting"]
    mc = s["monte_carlo"]
    lines += ["", "## Overfitting diagnostics",
              f"- Configurations tried: {ov['n_trials']}",
              f"- Probability of Backtest Overfitting (CSCV): {_f(ov['pbo'])}",
              f"- Deflated Sharpe Ratio (prob. true SR > luck): {_f(ov['dsr'])}",
              f"- Parameter stability (configs >= 50% of best Sharpe): {_f(s['sensitivity']['stability'], True)}", "",
              "## Monte Carlo (block bootstrap of OOS returns)"]
    if "error" in mc:
        lines.append(mc["error"])
    else:
        lines += [f"- Final return p5/p50/p95: {_f(mc['final_return']['p05'], True)} / {_f(mc['final_return']['p50'], True)} / {_f(mc['final_return']['p95'], True)}",
                  f"- Max drawdown p5/p50/p95: {_f(mc['max_drawdown']['p05'], True)} / {_f(mc['max_drawdown']['p50'], True)} / {_f(mc['max_drawdown']['p95'], True)}",
                  f"- Probability of loss: {_f(mc['prob_loss'], True)}"]
    rob = s["robustness"]
    lines += ["", "## Robustness", "| Scenario | Sharpe | Total return |", "|---|---|---|"]
    for k, v in rob.items():
        if isinstance(v, dict) and "sharpe" in v:
            lines.append(f"| {k} | {_f(v['sharpe'])} | {_f(v['total_return'], True)} |")
    lines.append(f"\nReturn by calendar year: {rob.get('by_year')}")
    if s.get("regimes"):
        lines += ["", "## Performance by market regime", "| Regime | Bars | Mean bar return (bp) | Sharpe |", "|---|---|---|---|"]
        for k, v in s["regimes"].items():
            lines.append(f"| {k} | {v['bars']} | {_f(v['mean_bar_return_bp'])} | {_f(v['sharpe'])} |")
    lines += ["", "## Research decision", f"**{s['decision']}**", ""] + [f"- {r}" for r in s["decision_reasons"]]
    if s.get("notes"):
        lines += ["", "## Limitations"] + [f"- {n}" for n in s["notes"]]
    return "\n".join(lines) + "\n"
