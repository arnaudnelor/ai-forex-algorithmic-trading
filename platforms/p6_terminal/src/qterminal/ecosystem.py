"""Ecosystem: wires the five platforms into one running system with one database, one event
bus, one audit trail and one configuration.

    P1 MarketIntelService --bars--> P3 SignalRuntime --signals--> P4 ExecutionEngine
                                                       P5 RiskEngine (signs/blocks) <-/
    P2 ResearchLab ---- strategy_stats (validated OOS) ----> P3 ranking/grades
    everything -> Repository (DB) + AuditTrail + EventBus -> P6 API / dashboards / alerts

`replay()` drives the whole pipeline over historical bars in SIMULATION mode - the same code
path as paper trading, with bars instead of live quotes.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from qcore.audit import AuditTrail
from qcore.bus import InMemoryBus, make_bus
from qcore.config import Settings, get_settings
from qcore.costs import CostModel
from qcore.db import Repository, init_db, make_engine
from qcore.instruments import REGISTRY
from qcore.jsonutil import jsonable
from qcore.metrics import performance_report
from qcore.models import TradingMode, utcnow
from qcore.security import DecisionSigner
from qcore.timeutil import BARS_PER_YEAR
from qexec.brokers.sim import SimulatedBroker
from qexec.engine import ExecutionConfig, ExecutionEngine
from qexec.live_guard import LiveTradingGuard
from qexec.oms import OrderManager
from qexec.watchdog import ConnectionWatchdog
from qmarket.service import MarketIntelService
from qresearch.lab import ResearchLab
from qresearch.ranking import rank_strategies
from qresearch.strategies import STRATEGIES
from qrisk.analytics import DEFAULT_SCENARIOS, historical_stress, position_notionals, scenario_shocks
from qrisk.engine import RiskEngine
from qrisk.limits import RiskLimits
from qsignals.evaluation import calibrate, stats_rows
from qsignals.runtime import SignalRuntime
from qsignals.service import SignalConfig, SignalService, StatsProvider

from .notify import AlertRouter, ConsoleNotifier, RateLimitedNotifier, TelegramNotifier
from .reports import ReportBuilder

log = logging.getLogger(__name__)


@dataclass
class ReplayResult:
    start: str
    end: str
    bars: int
    signals: int
    actionable_signals: int
    orders: int
    fills: int
    trades: int
    final_equity: float
    risk_state: str
    audit_ok: bool
    audit_records: int
    report_files: dict


class Ecosystem:
    def __init__(self, settings: Settings | None = None, mode: TradingMode = TradingMode.SIMULATION, profile: str = "swing") -> None:
        self.settings = st = settings or get_settings()
        st.data_dir.mkdir(parents=True, exist_ok=True)
        self.engine = make_engine(st.database_url)
        self.db_info = init_db(self.engine)
        self.repo = Repository(self.engine)
        self.audit = AuditTrail(self.repo, st.data_dir / "audit.jsonl")
        self.bus = make_bus(st.redis_url) if st.redis_url else InMemoryBus()
        self.market = MarketIntelService(self.repo, self.audit)
        self.cost = CostModel.retail_spread_only(st.account_currency)
        self.lab = ResearchLab(self.repo, Path("reports/lab_runs"), self.cost)  # ad-hoc studies; reports/research is owned by run_research.py
        self.limits = RiskLimits.load(st.config_dir / "risk_limits.yaml")
        self.signer = DecisionSigner(st.risk_signing_key.get_secret_value())
        self.risk = RiskEngine(self.limits, self.signer, self.repo, self.audit, self.bus)
        self.mode = mode
        self.live_guard = LiveTradingGuard(st.live_trading_enabled, st.config_dir / "live_authorization.yaml", self.limits.fingerprint())
        self.broker = SimulatedBroker(st.initial_balance, st.account_currency, self.cost)
        self.oms = OrderManager(self.broker, self.signer, mode, self.repo, self.audit, self.bus,
                                live_guard=self.live_guard if mode is TradingMode.LIVE else None)
        self._returns: pd.DataFrame | None = None
        self._now: datetime | None = None
        self.execution = ExecutionEngine(self.broker, self.oms, self.risk, st.account_currency, self.repo, self.audit, self.bus,
                                         ExecutionConfig(snapshot_every_s=0), returns_provider=self._returns_upto)
        self.watchdog = ConnectionWatchdog(self.broker, self.oms, self.risk)
        self.profile = profile
        self.signal_service = SignalService(cfg=SignalConfig(profile=profile))
        self.signals = SignalRuntime(self.signal_service, self.repo, self.bus, self.audit, window=600,
                                     risk_blocked=lambda: self.risk.entries_blocked)
        notifier = ConsoleNotifier()
        self.telegram_configured = bool(st.telegram_bot_token and st.telegram_chat_id)
        if self.telegram_configured:
            notifier = TelegramNotifier(st.telegram_bot_token.get_secret_value(), st.telegram_chat_id)
        self.notifier = RateLimitedNotifier(notifier)
        self.alerts = AlertRouter(self.bus, self.notifier)
        self.reports = ReportBuilder(self.repo, account=mode.value.lower(), out_dir=Path("reports/generated"))
        self.started_at = utcnow()
        self.data: dict[str, pd.DataFrame] = {}
        self.timeframe = "D1" if profile == "swing" else "M1"
        self.replay_status: dict = {"state": "idle"}

    # ------------------------------------------------------------------ setup
    def bootstrap(self, csv_folder: str | Path | None = None) -> dict:
        if not self.market.available_symbols(self.timeframe) and csv_folder and Path(csv_folder).exists():
            self.market.ingest_yahoo_folder(csv_folder)
        syms = self.market.available_symbols(self.timeframe)
        self.data = self.market.load(syms, self.timeframe)
        closes = pd.DataFrame({s: d["close"] for s, d in self.data.items()})
        self._all_returns = closes.pct_change()
        return {"symbols": syms, "bars": {s: len(d) for s, d in self.data.items()}}

    def _returns_upto(self) -> pd.DataFrame | None:
        R = getattr(self, "_all_returns", None)
        if R is None:
            return None
        return R.loc[: self._now] if self._now is not None else R  # never use returns after the current replay time

    def calibrate_signals(self, end_frac: float = 0.7, max_hold: int = 20) -> list[dict]:
        """Validate engines on the in-sample part only; store stats used for grading/ranking."""
        rows = []
        for s, df in self.data.items():
            F = self.signal_service.features(df)
            split = int(len(F) * end_frac)
            cal = calibrate(self.signal_service.engines, s, F, self.signal_service.htfs, 260, split,
                            REGISTRY.get(s).assumed_spread_pips, max_hold, self.signal_service.notrade, self.timeframe)
            rows += stats_rows(cal, s, self.timeframe)
        self.repo.upsert_strategy_stats(rows)
        self.signal_service.stats = StatsProvider.from_rows(rows)
        self.audit.record("signal_calibration", {"rows": len(rows), "validated": sum(r["validated"] for r in rows), "end_frac": end_frac})
        return rows

    # ------------------------------------------------------------------ simulation (end-to-end)
    async def replay(self, start_frac: float = 0.7, symbols: list[str] | None = None, export_reports: bool = True) -> ReplayResult:
        """Run P1 -> P3 -> P5 -> P4 over the out-of-sample bars (after the calibration window)."""
        self.replay_status = {"state": "running", "started": str(utcnow())}
        await self.broker.connect()
        syms = symbols or list(self.data)
        idx = sorted(set().union(*[set(self.data[s].index) for s in syms]))
        cut = idx[int(len(idx) * start_frac)]
        for s in syms:
            self.signals.seed(s, self.data[s].loc[: cut - pd.Timedelta(seconds=1)])
        steps = [t for t in idx if t >= cut]
        n_sig = n_act = 0
        for k, ts in enumerate(steps):
            self._now = ts.to_pydatetime()
            # 1) market data: fills at this bar's open, stops/targets inside the bar (P4 sim broker)
            for s in syms:
                df = self.data[s]
                if ts not in df.index:
                    continue
                r = df.loc[ts]
                await self.execution.on_bar(s, ts.to_pydatetime(), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                                            None if pd.isna(r.get("spread", np.nan)) else REGISTRY.get(s).to_pips(r["spread"]))
            # 2) decisions on the bar close (P3 -> P5 -> P4)
            for s in syms:
                df = self.data[s]
                if ts not in df.index:
                    continue
                r = df.loc[ts]
                sig = await self.signals.on_bar(s, {"ts": ts, "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]),
                                                    "close": float(r["close"])}, now=None)
                n_sig += 1
                if sig.is_actionable:
                    n_act += 1
                await self.execution.on_signal(sig, now=sig.ts)
            if k % 25 == 0:
                self.replay_status.update(progress=round(k / len(steps), 3), ts=str(ts))
                await asyncio.sleep(0)
        rec = await self.oms.reconcile("end_of_replay")
        ok, n, _ = self.audit.verify_chain()
        files = {}
        if export_reports:
            files = self.export_reports(steps[-1].date())
        acct = await self.broker.account()
        res = ReplayResult(str(cut), str(steps[-1]), len(steps), n_sig, n_act, len(self.oms.orders), len(self.oms.fills), len(self.oms.trades),
                           acct["equity"], self.risk.state.value, ok and rec["ok"], n, files)
        self.replay_status = {"state": "done", **vars(res)}
        return res

    def export_reports(self, last_day) -> dict:
        files = {}
        snap = self.risk_snapshot_sync()
        files["daily_trading"] = {k: str(v) for k, v in self.reports.export(self.reports.daily_trading(last_day), f"daily_trading_{last_day}").items()}
        files["daily_risk"] = {k: str(v) for k, v in self.reports.export(self.reports.daily_risk(last_day, snap), f"daily_risk_{last_day}").items()}
        files["weekly_strategy"] = {k: str(v) for k, v in self.reports.export(self.reports.weekly_strategy(last_day), f"weekly_strategy_{last_day}").items()}
        files["monthly_performance"] = {k: str(v) for k, v in self.reports.export(self.reports.monthly_performance(last_day.year, last_day.month),
                                                                                  f"monthly_performance_{last_day:%Y_%m}").items()}
        files["strategy_validation"] = {k: str(v) for k, v in self.reports.export(self.reports.strategy_validation(), "strategy_validation").items()}
        # full-period simulation report
        first = self.execution.eq.curve[0][0].date() if self.execution.eq.curve else last_day
        files["simulation_period"] = {k: str(v) for k, v in self.reports.export(self.reports.period_performance(first, last_day, "simulation_performance"),
                                                                                "simulation_performance").items()}
        return files

    # ------------------------------------------------------------------ dashboard snapshots
    def market_snapshot(self) -> dict:
        return jsonable(self.market.snapshot(self.timeframe, now=self._now))

    def signals_snapshot(self) -> dict:
        ranked = [s.model_dump(mode="json") for s in self.signals.ranked()]
        return {"latest_ranked": ranked, "history": jsonable(self.repo.recent_signals(300)),
                "engine_stats": jsonable(self.repo.strategy_stats())}

    async def execution_snapshot(self) -> dict:
        pos = await self.broker.positions()
        return jsonable({"mode": self.mode.value, "positions": [p.model_dump(mode="json") for p in pos],
                         "pending_orders": [o.model_dump(mode="json") for o in await self.broker.open_orders()],
                         "orders": self.repo.recent_orders(200), "fills": self.repo.recent_fills(300),
                         "trades": [t.model_dump(mode="json") for t in self.repo.trades()][-300:],
                         "report": self.execution.execution_report(), "account": await self.broker.account()})

    def performance_snapshot(self) -> dict:
        eq = self.repo.equity_curve(self.mode.value.lower())
        trades = self.repo.trades()
        if len(eq) < 2:
            return {"equity": [], "metrics": None, "note": "no equity history yet - run a simulation or paper session"}
        daily = eq.resample("1D").last().dropna()
        rep = performance_report(daily, BARS_PER_YEAR["D1"], trades).to_dict()
        pnl = daily.diff().dropna()
        by_strat = {}
        for t in trades:
            d = by_strat.setdefault(t.strategy_id, {"net_pnl": 0.0, "trades": 0, "wins": 0})
            d["net_pnl"] += t.net_pnl
            d["trades"] += 1
            d["wins"] += t.net_pnl > 0
        return jsonable({"equity": [{"time": int(ts.timestamp()), "value": float(v)} for ts, v in daily.items()], "metrics": rep,
                         "pnl_daily": {str(k.date()): float(v) for k, v in pnl.tail(60).items()},
                         "pnl_weekly": {str(k.date()): float(v) for k, v in pnl.resample("W-FRI").sum().tail(26).items()},
                         "pnl_monthly": {str(k.date()): float(v) for k, v in pnl.resample("ME").sum().items()},
                         "by_strategy": by_strat})

    def risk_snapshot_sync(self) -> dict:
        acct = {"equity": self.broker.ledger.equity(self.broker.mids), "balance": self.broker.ledger.balance}
        pos = [{"symbol": p.symbol, "units": p.units, "avg_price": p.avg_price, "strategy_id": p.strategy_id} for p in self.broker.ledger.open_positions()]
        from qrisk.engine import MarketState, PortfolioState

        pf = PortfolioState(acct["equity"], acct["balance"], self.execution.eq.day_start or acct["equity"], max(self.execution.eq.peak, acct["equity"]), pos,
                            self.settings.account_currency)
        mk = MarketState(dict(self.broker.mids), dict(self.execution.spreads), self._returns_upto(), self._now)
        snap = self.risk.snapshot(pf, mk)
        if pos and self.broker.mids:
            snap["scenarios"] = scenario_shocks(pos, self.broker.mids, self.settings.account_currency, DEFAULT_SCENARIOS)
            R = self._returns_upto()
            if R is not None:
                snap["historical_stress"] = historical_stress(position_notionals(pos, self.broker.mids, self.settings.account_currency), R.dropna(how="all").fillna(0))
        snap["incidents_db"] = self.repo.incidents(50)
        return jsonable(snap)

    def lab_snapshot(self) -> dict:
        runs = self.repo.backtest_runs(200)
        latest = {}
        for r in runs:
            latest.setdefault(r["strategy_id"], r)
        studies = []
        for r in latest.values():
            rob = r["robustness"] or {}
            studies.append({"strategy_id": r["strategy_id"], "decision": r["decision"], "out_of_sample": r["out_of_sample"] or {},
                            "in_sample": r["in_sample"] or {}, "walk_forward": r["walk_forward"], "robustness": rob.get("robustness") or {},
                            "overfitting": rob.get("overfitting") or {}, "sensitivity": {"stability": None}, "regimes": rob.get("regimes"),
                            "params": r["params"], "decision_reasons": r["decision_reasons"], "data_source": r["data_source"], "run_id": r["run_id"]})
        try:
            rk = rank_strategies([s | {"sensitivity": {"stability": 0}} for s in studies]).reset_index().to_dict("records")
        except Exception:
            rk = []
        return jsonable({"strategies": [{"id": k, "kind": c.kind, "spec": c.spec.to_dict(), "default_params": c.default_params,
                                          "param_grid": c.param_grid} for k, c in STRATEGIES.items()],
                         "studies": studies, "ranking": rk, "signal_engine_stats": self.repo.strategy_stats()})

    async def system_snapshot(self) -> dict:
        ok, n, bad = self.audit.verify_chain()
        db = self.repo.health()
        return jsonable({
            "ts": str(utcnow()), "uptime_s": (utcnow() - self.started_at).total_seconds(), "mode": self.mode.value,
            "components": {
                "database": {"status": "OK" if db["ok"] else "ERROR", **db, **self.db_info},
                "event_bus": {"status": "OK", "type": type(self.bus).__name__, "published": getattr(self.bus, "published", None), "errors": getattr(self.bus, "errors", None)},
                "data_feed": {"status": "HISTORICAL" if self.data else "NO_DATA", "symbols": list(self.data), "timeframe": self.timeframe,
                              "live_feeds": {"oanda": "credentials missing" if not self.settings.oanda_token else "configured (untested)",
                                             "ibkr": "requires TWS/Gateway (untested)", "dukascopy": "CLI download (run locally)"}},
                "execution_engine": {"status": "BLOCKED" if self.oms.blocked else "OK", "broker": self.broker.name, "connected": self.broker.is_connected(),
                                     "watchdog": self.watchdog.status},
                "risk_engine": {"status": self.risk.state.value, "reason": self.risk.state_reason},
                "signal_robot": {"status": self.replay_status.get("state", "idle"), "signals_in_memory": len(self.signals.history)},
                "notifications": {"telegram": "configured" if self.telegram_configured else "not configured (console only)",
                                  "sent": self.alerts.count, "suppressed": self.notifier.suppressed},
                "live_trading": {"enabled": False if self.mode is not TradingMode.LIVE else True, "guard": self.live_guard.status()[1]},
                "audit_trail": {"status": "OK" if ok else "TAMPERED", "records": n, "first_bad_seq": bad},
            },
            "replay": self.replay_status,
            "system_events": self.repo.system_events(50),
            "recent_audit": self.audit.recent(30),
        })
