"""qmulti CLI.

  qmulti scan [--out data/market] [--classes forex,stock] [--add TICKER ...] [--offline] [--no-intraday]
  qmulti export-research   copy research / simulation results into data/market for the web terminal
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from qcore.jsonutil import jsonable
from qcore.logging_setup import setup_logging

from .scan import run_scan
from .universe import ROOT, load_universe


def export_research(out: Path) -> dict:
    """Research summaries (P2) and the latest simulation (P4/P5/P6) as static JSON."""
    res_dir = ROOT / "reports" / "research"
    studies = []
    for p in sorted(res_dir.glob("*.json")):
        if p.name == "diagnostics.json":
            continue
        s = json.loads(p.read_text())
        studies.append({k: s.get(k) for k in ("strategy_id", "decision", "decision_reasons", "params", "period", "data_source", "in_sample",
                                               "out_of_sample", "walk_forward", "overfitting", "monte_carlo", "notes", "assumed_spread")}
                       | {"spec": s.get("spec"), "robustness": {k: v for k, v in (s.get("robustness") or {}).items() if k != "by_year"},
                          "by_year": (s.get("robustness") or {}).get("by_year")})
    sim = {}
    gen = ROOT / "reports" / "generated" / "simulation_performance.json"
    if gen.exists():
        sim["performance"] = json.loads(gen.read_text())
    risk = sorted((ROOT / "reports" / "generated").glob("daily_risk_*.json"))
    if risk:
        sim["risk"] = json.loads(risk[-1].read_text())
    trade = sorted((ROOT / "reports" / "generated").glob("daily_trading_*.json"))
    if trade:
        sim["trading"] = json.loads(trade[-1].read_text())
    e2e = ROOT / "reports" / "E2E_RESULT.md"
    out.mkdir(parents=True, exist_ok=True)
    (out / "research.json").write_text(json.dumps(jsonable({"studies": studies, "label": "backtested (daily Yahoo FX data, assumed spreads)"})))
    (out / "simulation.json").write_text(json.dumps(jsonable({**sim, "label": "simulated (historical replay, not real trading)",
                                                             "e2e": e2e.read_text() if e2e.exists() else None})))
    return {"studies": len(studies), "simulation": bool(sim)}


def main(argv: list[str] | None = None) -> None:
    setup_logging("INFO")
    p = argparse.ArgumentParser("qmulti")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--out", default=str(ROOT / "data" / "market"))
    s.add_argument("--classes", default="")
    s.add_argument("--add", nargs="*", default=[], help="extra Yahoo tickers (dynamic universe expansion)")
    s.add_argument("--offline", action="store_true", help="no network: local CSV + cache only")
    s.add_argument("--no-intraday", action="store_true")
    s.add_argument("--no-history", action="store_true")
    s.add_argument("--local-csv", default=str(ROOT / "data" / "raw" / "yahoo_daily"))
    po = sub.add_parser("post", help="track record, portfolio risk, alerts (+Telegram if configured)")
    po.add_argument("--out", default=str(ROOT / "data" / "market"))
    po.add_argument("--limits", default=str(ROOT / "config" / "risk_limits.json"))
    e = sub.add_parser("export-research")
    e.add_argument("--out", default=str(ROOT / "data" / "market"))
    a = p.parse_args(argv)
    if a.cmd == "scan":
        classes = set(a.classes.split(",")) if a.classes else None
        assets = load_universe(classes=classes, extra_ids=a.add)
        snap = run_scan(a.out, assets, intraday=not a.no_intraday, with_history=not a.no_history,
                        local_csv=a.local_csv if Path(a.local_csv).exists() else None, offline=a.offline)
        logging.getLogger("qmulti").info("scan done: %s/%s instruments with data", snap["counts"]["with_data"], snap["counts"]["universe"])
    elif a.cmd == "post":
        from .post import run_post

        print(run_post(a.out, a.limits))
    else:
        print(export_research(Path(a.out)))


if __name__ == "__main__":
    main()
