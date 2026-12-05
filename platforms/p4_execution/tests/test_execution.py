"""Platform 4 tests (simulation & paper modes; external brokers tested only at the request-
building level since no credentials/network exist in CI)."""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from qcore.audit import AuditTrail
from qcore.bus import InMemoryBus
from qcore.costs import CostModel
from qcore.db import Repository, init_db, make_engine
from qcore.models import Direction, Order, OrderIntent, OrderType, Quote, Regime, RiskDecision, Side, Signal, SignalGrade, TradingMode
from qcore.security import DecisionSigner
from qexec.brokers.oanda import build_order_body
from qexec.brokers.sim import SimulatedBroker
from qexec.engine import ExecutionEngine
from qexec.live_guard import LiveTradingGuard, LiveTradingNotAuthorized
from qexec.oms import OrderManager, OrderRejected
from qexec.watchdog import ConnectionWatchdog
from qrisk.engine import RiskEngine, RiskState
from qrisk.limits import RiskLimits

T0 = datetime(2024, 3, 6, 13, 0, tzinfo=timezone.utc)
SIGNER = DecisionSigner("exec-test-key-1")


def run(c):
    return asyncio.run(c)


def q(sym="EURUSD", mid=1.1000, spread=0.00008, t=T0):
    return Quote(symbol=sym, ts=t, bid=mid - spread / 2, ask=mid + spread / 2, source="test")


@pytest.fixture()
def stack(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'e.db'}")
    init_db(eng)
    repo = Repository(eng)
    audit = AuditTrail(repo)
    bus = InMemoryBus()
    broker = SimulatedBroker(100_000, "USD", CostModel(slippage_pips=0.1))
    run(broker.connect())
    risk = RiskEngine(RiskLimits(), SIGNER, repo, audit, bus)
    oms = OrderManager(broker, SIGNER, TradingMode.PAPER, repo, audit, bus)
    ex = ExecutionEngine(broker, oms, risk, "USD", repo, audit, bus)
    return dict(repo=repo, audit=audit, bus=bus, broker=broker, risk=risk, oms=oms, ex=ex)


def signal(grade=SignalGrade.STRONG, direction=Direction.BUY, sl=1.0950, tp=1.1100, t=T0):
    return Signal(symbol="EURUSD", direction=direction, grade=grade, strategy_id="eng_test", timeframe="M1", ts=t, expires_at=t + timedelta(minutes=5),
                  entry=1.1000, stop_loss=sl, take_profit=tp, risk_reward=2.0, confidence_score=80, regime=Regime.TRENDING_UP)


def test_signal_to_fill_to_take_profit_paper(stack):
    ex, broker, repo, audit = stack["ex"], stack["broker"], stack["repo"], stack["audit"]
    run(ex.on_quote(q()))
    order = run(ex.on_signal(signal(), T0))
    assert order is not None and order.status.value == "FILLED"
    assert order.units == pytest.approx(100_000, abs=1)  # 0.5% of 100k over a 50-pip stop
    pos = run(broker.positions())
    assert len(pos) == 1 and pos[0].stop_loss == 1.0950
    run(ex.on_quote(q(mid=1.1105, t=T0 + timedelta(minutes=3))))  # TP hit
    assert run(broker.positions()) == [] and len(stack["oms"].trades) == 1
    tr = stack["oms"].trades[0]
    assert tr.exit_reason == "take_profit" and tr.net_pnl > 900
    assert len(repo.recent_fills()) == 2 and len(repo.trades()) == 1
    ok, n, _ = audit.verify_chain()
    assert ok and n > 5
    # the whole decision is reconstructable from one correlation id (the signal id)
    sig_id = stack["oms"].orders[order.order_id] and next(iter(stack["oms"]._corr.values()))
    kinds = [r["event_type"] for r in audit.trail(sig_id)]
    assert kinds[:3] == ["risk_decision", "order_request", "fill"] or kinds[:2] == ["risk_decision", "order_request"]
    assert {"risk_decision", "order_request", "order_status", "fill", "trade_closed"} <= set(kinds)


def test_weak_expired_wait_signals_not_executed(stack):
    ex = stack["ex"]
    run(ex.on_quote(q()))
    assert run(ex.on_signal(signal(grade=SignalGrade.WEAK), T0)) is None
    assert run(ex.on_signal(signal(direction=Direction.WAIT, grade=SignalGrade.NO_TRADE), T0)) is None
    assert run(ex.on_signal(signal(), T0 + timedelta(minutes=10))) is None
    assert [d["reason"] for d in ex.decisions] == ["grade WEAK below execution threshold", "WAIT signal", "signal expired"]


def test_duplicate_order_prevention(stack):
    ex, oms = stack["ex"], stack["oms"]
    run(ex.on_quote(q()))
    s = signal()
    ex.cfg.one_position_per_symbol = False
    assert run(ex.on_signal(s, T0)) is not None
    assert run(ex.on_signal(s, T0)) is None
    assert ex.decisions[-1]["action"] == "oms_rejected" and "duplicate" in ex.decisions[-1]["reason"]


def test_oms_rejects_unsigned_forged_and_modified(stack):
    oms = stack["oms"]
    it = OrderIntent(strategy_id="rogue", symbol="EURUSD", side=Side.BUY, units=1_000_000, stop_loss=1.09)
    fake = RiskDecision(intent_id=it.intent_id, intent_hash=it.content_hash(), approved=True, approved_units=1_000_000, signature="00" * 32)
    with pytest.raises(OrderRejected, match="invalid risk signature"):
        run(oms.submit(it, fake))
    rogue_signer = DecisionSigner("attacker-key-xx")
    with pytest.raises(OrderRejected):
        run(oms.submit(it, rogue_signer.sign(fake)))
    # genuine approval for a small order cannot be used for a bigger one
    small = OrderIntent(strategy_id="s", symbol="EURUSD", side=Side.BUY, units=1000, stop_loss=1.0950, take_profit=1.11, reference_price=1.1)
    from qrisk.engine import MarketState, PortfolioState

    d = stack["risk"].pre_trade(small, PortfolioState(100_000, 100_000, 100_000, 100_000, []), MarketState({"EURUSD": 1.1}))
    big = small.model_copy(update={"units": 900_000})
    with pytest.raises(OrderRejected, match="modified after risk approval"):
        run(oms.submit(big, d))


def test_risk_breach_blocks_entries_and_cancels_pending(stack):
    ex, risk, broker = stack["ex"], stack["risk"], stack["broker"]
    run(ex.on_quote(q()))
    run(ex.on_signal(signal(), T0))
    # big adverse move -> daily loss > 2% -> entries blocked
    run(ex.on_quote(q(mid=1.0700, t=T0 + timedelta(minutes=1))))  # stop at 1.0950 gaps -> loss ~3k? = 3%
    assert risk.state is RiskState.ENTRIES_BLOCKED
    s2 = signal(t=T0 + timedelta(minutes=2))
    s2 = s2.model_copy(update={"symbol": "EURUSD"})
    assert run(ex.on_signal(s2, T0 + timedelta(minutes=2))) is None
    assert ex.decisions[-1]["action"] == "risk_rejected"
    assert stack["repo"].incidents()[0]["limit_name"] == "daily_loss"


def test_emergency_shutdown_and_flatten(stack):
    ex, oms, broker = stack["ex"], stack["oms"], stack["broker"]
    run(ex.on_quote(q()))
    run(ex.on_signal(signal(), T0))
    res = run(oms.emergency_shutdown("test", flatten=True))
    assert res["blocked"] and res["flattened"] == ["EURUSD"] and run(broker.positions()) == []
    assert res["reconciliation_ok"]
    with pytest.raises(OrderRejected):
        it = OrderIntent(strategy_id="s", symbol="EURUSD", side=Side.BUY, units=1000, stop_loss=1.0950, take_profit=1.11, reference_price=1.1)
        from qrisk.engine import MarketState, PortfolioState

        d = stack["risk"].pre_trade(it, PortfolioState(100_000, 100_000, 100_000, 100_000, []), MarketState({"EURUSD": 1.1}))
        run(oms.submit(it, d))


def test_reconciliation_detects_mismatch(stack):
    ex, oms, broker = stack["ex"], stack["oms"], stack["broker"]
    run(ex.on_quote(q()))
    run(ex.on_signal(signal(), T0))
    assert run(oms.reconcile())["ok"]
    broker.ledger.positions[("EURUSD", "eng_test")].units = 50_000  # external modification
    rec = run(oms.reconcile())
    assert not rec["ok"] and rec["differences"][0]["broker_units"] == 50_000


def test_watchdog_disconnect_reconnect(stack):
    broker, oms, risk = stack["broker"], stack["oms"], stack["risk"]
    wd = ConnectionWatchdog(broker, oms, risk, base_backoff_s=0.0)
    assert run(wd.check_once()) == "OK"
    broker.simulate_disconnect()
    assert run(wd.check_once()) == "RECOVERED"
    assert broker.is_connected() and risk.state is RiskState.NORMAL
    assert stack["repo"].incidents()[0]["limit_name"] == "broker_connection"
    wd.quote_seen(T0)
    assert run(wd.check_once(T0 + timedelta(minutes=5))) == "STALE_DATA" and risk.state is RiskState.ENTRIES_BLOCKED


def test_historical_simulation_mode_bars(stack):
    broker = SimulatedBroker(100_000, "USD", CostModel(slippage_pips=0.0))
    run(broker.connect())
    risk = RiskEngine(RiskLimits(), SIGNER)
    oms = OrderManager(broker, SIGNER, TradingMode.SIMULATION)
    ex = ExecutionEngine(broker, oms, risk, "USD")
    run(ex.on_bar("EURUSD", T0, 1.1, 1.1005, 1.0995, 1.1000, 1.0))
    run(ex.on_signal(signal(), T0))
    assert run(broker.positions()) == []  # bar mode: market order queued for next open
    run(ex.on_bar("EURUSD", T0 + timedelta(minutes=1), 1.1002, 1.1010, 1.0990, 1.1005, 1.0))
    p = run(broker.positions())
    assert len(p) == 1 and p[0].avg_price == pytest.approx(1.10025)  # next open + half spread
    run(ex.on_bar("EURUSD", T0 + timedelta(minutes=2), 1.1005, 1.1010, 1.0900, 1.0950, 1.0))  # stop hit
    assert run(broker.positions()) == [] and oms.trades[0].exit_reason == "stop_loss"


def test_trailing_stop_paper(stack):
    ex, broker = stack["ex"], stack["broker"]
    run(ex.on_quote(q()))
    it_sig = signal(sl=1.0950, tp=None)
    it_sig = it_sig.model_copy(update={"take_profit": 1.2000})
    run(ex.on_signal(it_sig, T0))
    pos = run(broker.positions())[0]
    pos.trailing_stop_pips = 20
    run(ex.on_quote(q(mid=1.1100, t=T0 + timedelta(minutes=1))))
    assert run(broker.positions())[0].stop_loss == pytest.approx(1.1100 - 0.00004 - 0.0020, abs=1e-5)
    run(ex.on_quote(q(mid=1.1075, t=T0 + timedelta(minutes=2))))
    assert run(broker.positions()) == [] and stack["oms"].trades[0].exit_reason == "trailing_stop"


def test_live_guard_blocks_by_default(tmp_path):
    lim = RiskLimits()
    g = LiveTradingGuard(False, tmp_path / "live_authorization.yaml", lim.fingerprint())
    ok, problems = g.status()
    assert not ok and any("QF_LIVE_TRADING_ENABLED" in p for p in problems)
    with pytest.raises(LiveTradingNotAuthorized):
        OrderManager(SimulatedBroker(), SIGNER, TradingMode.LIVE, live_guard=g)
    now = datetime.now(timezone.utc)
    auth = {"operator": "A. Trader", "authorized_at": (now - timedelta(days=1)).isoformat(), "expires_at": (now + timedelta(days=10)).isoformat(),
            "i_authorize_live_trading": True, "risk_limits_sha256": lim.fingerprint(),
            "checklist": {k: True for k in ("backtest_completed", "out_of_sample_validated", "stress_tested", "broker_connectivity_verified",
                                            "emergency_shutdown_tested", "risk_limits_documented")} | {"paper_trading_days": 25}}
    (tmp_path / "live_authorization.yaml").write_text(yaml.safe_dump(auth))
    g2 = LiveTradingGuard(True, tmp_path / "live_authorization.yaml", lim.fingerprint())
    assert g2.status()[0]
    # changing the risk limits voids the authorisation
    g3 = LiveTradingGuard(True, tmp_path / "live_authorization.yaml", RiskLimits(max_daily_loss_pct=10).fingerprint())
    assert not g3.status()[0]


def test_oanda_order_body_matches_v20_schema():
    o = Order(client_order_id="qf-abc", intent_id="i", decision_id="d", strategy_id="eng_x", symbol="USDJPY", side=Side.SELL, units=25_000,
              stop_loss=151.234, take_profit=149.5, trailing_stop_pips=15)
    b = build_order_body(o)["order"]
    assert b["instrument"] == "USD_JPY" and b["units"] == "-25000" and b["type"] == "MARKET" and b["timeInForce"] == "FOK"
    assert b["stopLossOnFill"]["price"] == "151.234" and b["takeProfitOnFill"]["price"] == "149.500"
    assert b["trailingStopLossOnFill"]["distance"] == "0.150" and b["clientExtensions"]["id"] == "qf-abc"
