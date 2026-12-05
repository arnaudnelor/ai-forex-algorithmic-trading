"""End-to-end acceptance run: demonstrates the 10 acceptance criteria of the brief on real data.

  python scripts/run_e2e.py [--db sqlite:///data/e2e.db] [--start-frac 0.7]

Writes reports/E2E_RESULT.md and exits non-zero if any criterion fails.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=f"sqlite:///{ROOT / 'data' / 'e2e.db'}")
    ap.add_argument("--start-frac", type=float, default=0.7)
    ap.add_argument("--csv", default=str(ROOT / "data" / "raw" / "yahoo_daily"))
    a = ap.parse_args()

    from qcore.config import Settings
    from qcore.logging_setup import setup_logging
    from qcore.models import OrderIntent, Side
    from qmarket.realtime import RealtimeEngine, ReplayFeed
    from qresearch.lab import StudyConfig
    from qterminal.ecosystem import Ecosystem

    setup_logging("WARNING")
    t0 = time.time()
    if a.db.startswith("sqlite:///"):
        p = Path(a.db.replace("sqlite:///", ""))
        if p.exists():
            p.unlink()  # fresh database for a reproducible run (only the e2e file)
    st = Settings(database_url=a.db)
    eco = Ecosystem(st)
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        results.append((name, bool(ok), detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

    # 1. market data collected (historical ingestion + real-time engine on a replayed feed)
    boot = eco.bootstrap(a.csv)
    q = {r["symbol"]: r for r in eco.repo.latest_quality_reports()}
    rt_src = {s: d.tail(30) for s, d in eco.data.items() if s in ("EURUSD", "USDJPY")}
    rt = RealtimeEngine(lambda: ReplayFeed(rt_src, path=True).stream(), eco.repo, eco.bus, "D1", source="realtime_replay")
    health = await rt.run()
    check("1. Market data collected", len(boot["symbols"]) >= 5 and all(v["passed"] for v in q.values()) and health.bars == 60,
          f"{len(boot['symbols'])} pairs ingested & validated (scores {sorted({v['score'] for v in q.values()})}); "
          f"real-time engine processed {health.quotes} quotes -> {health.bars} bars")

    # 2. stored & retrieved
    inv = eco.repo.bar_inventory()
    back = eco.repo.load_bars("EURUSD", "D1")
    check("2. Data stored and retrieved", len(back) == len(eco.data["EURUSD"]) and (back["close"].values == eco.data["EURUSD"]["close"].values).all(),
          f"{sum(r['bars'] for r in inv)} bars in {eco.repo.dialect}; EURUSD round-trip identical ({len(back)} bars)")

    # 3. strategies backtested (two full validation studies, persisted)
    s1 = eco.lab.study("stat_arb", eco.data, StudyConfig(wf_folds=3, mc_sims=300), "db")
    s2 = eco.lab.study("ma_crossover", eco.data, StudyConfig(wf_folds=3, mc_sims=300), "db")
    runs = eco.repo.backtest_runs()
    check("3. Strategies backtested", len(runs) >= 2 and s1["walk_forward"] and "folds" in s1["walk_forward"],
          f"stat_arb -> {s1['decision']} (OOS Sharpe {s1['out_of_sample']['sharpe']:.2f}); ma_crossover -> {s2['decision']} "
          f"(OOS Sharpe {s2['out_of_sample']['sharpe']:.2f}); {len(runs)} runs persisted")

    # 4.-7. signals -> risk -> simulated execution -> monitoring
    rows = eco.calibrate_signals(a.start_frac)
    res = await eco.replay(a.start_frac)
    check("4. Trading signals generated", res.signals > 0 and res.actionable_signals > 0,
          f"{res.signals} signals over {res.bars} bars ({res.actionable_signals} STRONG/MODERATE); engines validated in-sample: "
          f"{sum(r['validated'] for r in rows)}/{len(rows)}")
    decisions = [r for r in eco.audit.recent(100000) if r["event_type"] == "risk_decision"]
    from qrisk.engine import MarketState, PortfolioState

    probe = OrderIntent(strategy_id="e2e_probe", symbol="EURUSD", side=Side.BUY, units=50_000_000, reference_price=1.1, stop_loss=None)
    pdx = eco.risk.pre_trade(probe, PortfolioState(100_000, 100_000, 100_000, 100_000, []), MarketState({"EURUSD": 1.1}))
    check("5. Signals evaluated by risk controls", len(decisions) > 0 and not pdx.approved,
          f"{len(decisions)} signed risk decisions; probe order without stop / oversize rejected: {[c.name for c in pdx.checks if not c.passed]}")
    check("6. Orders executed in simulation", res.orders > 0 and res.fills > 0,
          f"{res.orders} orders, {res.fills} fills, {res.trades} closed trades (mode SIMULATION, bar fills at next open)")
    ex = await eco.execution_snapshot()
    eq = eco.repo.equity_curve("simulation")
    check("7. Positions monitored", len(eq) >= res.bars and "positions" in ex,
          f"{len(eq)} equity snapshots; {len(ex['positions'])} open position(s) at end; reconciliation ok={res.audit_ok}")

    # 8. performance
    perf = eco.performance_snapshot()
    m = perf.get("metrics") or {}
    check("8. Performance calculated", m.get("sharpe") is not None,
          f"final equity {res.final_equity:,.2f}; total return {m.get('total_return', 0):.2%}; Sharpe {m.get('sharpe', 0):.2f}; "
          f"max DD {m.get('max_drawdown', 0):.2%}; trades {m.get('n_trades')}")

    # 9. reports
    files = [Path(p) for kinds in res.report_files.values() for p in kinds.values()]
    check("9. Reports generated", files and all(f.exists() and f.stat().st_size > 100 for f in files),
          f"{len(files)} files ({', '.join(sorted(res.report_files))}) in JSON/MD/XLSX/PDF")

    # 10. modules communicate (bus, audit, API)
    import httpx

    from qterminal.api import create_app

    app = create_app(eco)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://e2e") as c:
        codes = {ep: (await c.get(f"/api/{ep}")).status_code for ep in ("market", "signals", "execution", "performance", "risk", "lab", "system")}
    ok_chain, n_audit, _ = eco.audit.verify_chain()
    trail = eco.audit.trail(next(iter(eco.oms._corr.values()))) if eco.oms._corr else []
    check("10. All modules communicate", all(v == 200 for v in codes.values()) and ok_chain and len(trail) >= 3,
          f"API {codes}; bus messages {getattr(eco.bus, 'published', '?')}; audit chain verified ({n_audit} records); "
          f"one decision reconstructed: {[r['event_type'] for r in trail][:8]}")

    passed = all(ok for _, ok, _ in results)
    md = ["# End-to-end acceptance run", "", f"Run at {datetime.now(timezone.utc).isoformat()} - database `{eco.repo.dialect}` - "
          f"{time.time() - t0:.0f}s - data: user Yahoo daily files (rebuilt snapshot bars), mode SIMULATION", "",
          "| Criterion | Result | Evidence |", "|---|---|---|"]
    md += [f"| {n} | {'PASS' if ok else 'FAIL'} | {d} |" for n, ok, d in results]
    md += ["", f"**Overall: {'PASS' if passed else 'FAIL'}**", "",
           "Simulation results on daily data are a plumbing demonstration, not evidence of a tradable edge.", "",
           "```json", json.dumps({k: v for k, v in vars(res).items() if k != "report_files"}, indent=2, default=str), "```"]
    out = ROOT / "reports" / "E2E_RESULT.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n")
    print(f"\nOVERALL: {'PASS' if passed else 'FAIL'}  ({time.time() - t0:.0f}s)  -> {out}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
