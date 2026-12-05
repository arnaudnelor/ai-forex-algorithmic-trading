"""Run the full research programme on stored data and write reports.

  python scripts/run_research.py [--timeframe D1] [--out reports/research] [--fast]

Outputs per strategy: <id>.md + <id>.json, plus SUMMARY.md (comparison + ranking),
statistical diagnostics and ML evaluation. Every number is produced by this run.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
warnings.filterwarnings("ignore")

from qcore.config import get_settings  # noqa: E402
from qcore.costs import CostModel  # noqa: E402
from qcore.db import Repository, init_db, make_engine  # noqa: E402
from qcore.jsonutil import jsonable  # noqa: E402
from qcore.logging_setup import setup_logging  # noqa: E402
from qmarket.adapters.csv_files import load_folder  # noqa: E402
from qmarket.analytics import classify_regime_series  # noqa: E402
from qmarket.service import MarketIntelService  # noqa: E402
from qresearch import ml, stats  # noqa: E402
from qresearch.lab import ResearchLab, StudyConfig, compare  # noqa: E402
from qresearch.ranking import rank_strategies  # noqa: E402
from qresearch.strategies import CORE_TEN, SCALPING  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeframe", default="D1")
    ap.add_argument("--out", default=str(ROOT / "reports" / "research"))
    ap.add_argument("--fast", action="store_true", help="fewer folds / MC sims")
    ap.add_argument("--csv", default=str(ROOT / "data" / "raw" / "yahoo_daily"), help="ingest this folder first if DB empty")
    args = ap.parse_args()
    setup_logging("WARNING")
    st = get_settings()
    st.data_dir.mkdir(parents=True, exist_ok=True)
    eng = make_engine(st.database_url)
    init_db(eng)
    repo = Repository(eng)
    svc = MarketIntelService(repo)
    if not svc.available_symbols(args.timeframe) and Path(args.csv).exists():
        svc.ingest_yahoo_folder(args.csv)
    syms = svc.available_symbols(args.timeframe)
    data = svc.load(syms, args.timeframe)
    if not data:
        sys.exit("no data available")
    src = next(iter(data.values())).attrs.get("source", "db")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = StudyConfig(timeframe=args.timeframe, wf_folds=3 if args.fast else 4, mc_sims=300 if args.fast else 1000)
    lab = ResearchLab(repo, out, CostModel.retail_spread_only(st.account_currency))
    regimes = classify_regime_series(data["EURUSD"] if "EURUSD" in data else next(iter(data.values())))
    studies = []
    for sid in CORE_TEN + SCALPING:
        t = time.time()
        s = lab.study(sid, data, cfg, src, regimes)
        studies.append(s)
        print(f"{sid:28s} {s['decision']:28s} {time.time() - t:6.1f}s")

    cmp_df = compare(studies)
    rank_df = rank_strategies(studies)
    diag = {s: stats.full_diagnostics(d["close"]) for s, d in data.items()}
    coint = {}
    for a, b in [("AUDUSD", "NZDUSD"), ("EURUSD", "GBPUSD"), ("EURUSD", "USDCHF")]:
        if a in data and b in data:
            coint[f"{a}/{b}"] = stats.cointegration(data[a]["close"], data[b]["close"])
    ml_rows = {}
    for s in [x for x in ("EURUSD", "USDJPY", "GBPUSD") if x in data]:
        inst_spread = 1.2e-4 if s != "USDJPY" else 1.2e-2 / data[s]["close"].iloc[-1]
        ml_rows[s] = ml.evaluate_models(data[s], cost_per_turn=inst_spread / 2 + 0.2e-4).reset_index().to_dict("records")
        ml_rows[s + "_qlearning"] = ml.q_learning_trader(data[s], inst_spread / 2 + 0.2e-4)
    lstm = ml.evaluate_lstm(data["EURUSD"], 0.8e-4) if "EURUSD" in data else None
    (out / "diagnostics.json").write_text(json.dumps(jsonable({"diagnostics": diag, "cointegration": coint, "ml": ml_rows, "lstm": lstm}), indent=2))

    lines = ["# Research programme summary", "",
             f"Data: `{src}` timeframe {args.timeframe}, symbols {', '.join(syms)}, "
             f"{min(d.index[0] for d in data.values()).date()} -> {max(d.index[-1] for d in data.values()).date()}", "",
             "All results are produced by `scripts/run_research.py` from the stored data. Costs use ASSUMED spreads where the "
             "source has no bid/ask (Yahoo). No strategy is approved for live trading by research alone.", "",
             "## Comparison", "", cmp_df.round(3).to_markdown(), "", "## Ranking (strategy ranking engine)", "",
             rank_df.round(3).to_markdown() if len(rank_df) else "n/a", "", "## Cointegration tests", ""]
    for k, v in coint.items():
        lines.append(f"- {k}: Engle-Granger p={v['p_value']:.3f}, hedge ratio {v['hedge_ratio']:.3f}, half-life {v['half_life'] and round(v['half_life'], 1)} bars")
    lines += ["", "## Machine-learning evaluation (purged walk-forward, net of costs)", "",
              "> Multiple-testing caution: ~8 models x 3 pairs are evaluated, so a few RETAIN verdicts are expected by chance alone.",
              "> Treat RETAIN as a hypothesis for a fresh hold-out / paper test, not as a validated edge. Before the snapshot-close",
              "> rebuild (see DEVELOPMENT_LOG), these models showed Sharpe ~2 purely from look-ahead in the vendor's high/low.", ""]
    for s, rows in ml_rows.items():
        if isinstance(rows, list):
            lines.append(f"### {s}")
            lines.append("| model | OOS Sharpe (net) | hit rate | verdict |\n|---|---|---|---|")
            lines += [f"| {r['model']} | {r['oos_sharpe_net']} | {r['hit_rate']} | {r['verdict']} |" for r in rows]
            lines.append("")
        else:
            lines.append(f"- {s}: Q-learning OOS Sharpe {rows['oos_sharpe_net']:.2f} -> {rows['verdict']}")
    lines += ["", f"LSTM: {lstm}", ""]
    (out / "SUMMARY.md").write_text("\n".join(lines))
    print(cmp_df.round(2).to_string())
    print("\nreports written to", out)


if __name__ == "__main__":
    main()
