"""Platform 5 tests."""
import asyncio
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qcore.bus import InMemoryBus
from qcore.models import ClosedTrade, OrderIntent, Side, utcnow
from qcore.security import DecisionSigner
from qrisk.analytics import DEFAULT_SCENARIOS, currency_exposure, historical_stress, position_notionals, scenario_shocks, var_cvar
from qrisk.engine import MarketState, PortfolioState, RiskEngine, RiskState
from qrisk.limits import RiskLimits

MIDS = {"EURUSD": 1.10, "GBPUSD": 1.25, "USDJPY": 150.0, "AUDUSD": 0.66, "USDCAD": 1.36}
SIGNER = DecisionSigner("test-key-123456")


def pf(equity=100_000, positions=None, day_start=100_000, peak=100_000):
    return PortfolioState(equity=equity, balance=equity, day_start_equity=day_start, peak_equity=peak, positions=positions or [])


def returns(n=300, seed=0):
    rng = np.random.default_rng(seed)
    base = rng.normal(0, 0.005, n)
    return pd.DataFrame({"EURUSD": base + rng.normal(0, 0.002, n), "GBPUSD": base + rng.normal(0, 0.002, n),
                         "USDJPY": rng.normal(0, 0.006, n), "AUDUSD": rng.normal(0, 0.007, n), "USDCAD": rng.normal(0, 0.004, n)},
                        index=pd.bdate_range("2023-01-01", periods=n, tz="UTC"))


def intent(sym="EURUSD", side=Side.BUY, units=100_000, sl=1.0950, tp=1.1100, **kw):
    return OrderIntent(strategy_id="s1", symbol=sym, side=side, units=units, stop_loss=sl, take_profit=tp, reference_price=MIDS[sym], **kw)


def test_approves_and_signs_valid_trade():
    re = RiskEngine(RiskLimits(), SIGNER)
    it = intent()
    d = re.pre_trade(it, pf(), MarketState(MIDS, {"EURUSD": 0.8}, returns()))
    assert d.approved, d.reasons
    assert SIGNER.verify(d, it)[0]
    assert d.approved_units == 100_000  # 50 pips x 100k = $500 = 0.5% of equity


def test_downsizes_to_max_risk_per_trade():
    re = RiskEngine(RiskLimits(max_risk_per_trade_pct=0.25), SIGNER)
    d = re.pre_trade(intent(units=1_000_000), pf(), MarketState(MIDS, {"EURUSD": 0.8}))
    assert d.approved and d.approved_units == pytest.approx(50_000, abs=1)


@pytest.mark.parametrize("change,check", [
    (dict(sl=None), "stop_loss_present"),
    (dict(sl=1.1050), "stop_side"),
    (dict(tp=1.1010), "reward_risk"),
])
def test_rejects_bad_orders(change, check):
    re = RiskEngine(RiskLimits(), SIGNER)
    kw = dict(sl=1.0950, tp=1.1100) | change
    d = re.pre_trade(intent(**kw), pf(), MarketState(MIDS, {"EURUSD": 0.8}))
    assert not d.approved and any(c.name == check and not c.passed for c in d.checks)
    assert not SIGNER.verify(d)[0]


def test_rejects_wide_spread_daily_loss_drawdown_and_positions():
    re = RiskEngine(RiskLimits(max_open_positions=2), SIGNER)
    assert not re.pre_trade(intent(), pf(), MarketState(MIDS, {"EURUSD": 4.0})).approved
    assert not re.pre_trade(intent(), pf(equity=97_000), MarketState(MIDS)).approved  # -3% day
    assert not re.pre_trade(intent(), pf(equity=91_000, day_start=91_500, peak=100_000), MarketState(MIDS)).approved  # -9% DD
    two = [{"symbol": "USDJPY", "units": 50_000, "avg_price": 150, "strategy_id": "x"}, {"symbol": "AUDUSD", "units": 50_000, "avg_price": 0.66, "strategy_id": "x"}]
    d = re.pre_trade(intent(), pf(positions=two), MarketState(MIDS))
    assert not d.approved and any(c.name == "max_open_positions" for c in d.checks if not c.passed)


def test_correlated_positions_blocked():
    re = RiskEngine(RiskLimits(max_correlated_positions=1, correlation_threshold=0.7), SIGNER)
    pos = [{"symbol": "GBPUSD", "units": 50_000, "avg_price": 1.25, "strategy_id": "x"}]
    d = re.pre_trade(intent(), pf(positions=pos), MarketState(MIDS, {}, returns()))
    assert not d.approved and any(c.name == "correlated_positions" for c in d.checks if not c.passed)
    d2 = re.pre_trade(intent(side=Side.SELL, sl=1.1050, tp=1.0900), pf(positions=pos), MarketState(MIDS, {}, returns()))
    assert all(c.passed for c in d2.checks if c.name == "correlated_positions")  # opposite bet = hedge


def test_signature_cannot_be_reused_or_forged():
    re = RiskEngine(RiskLimits(), SIGNER)
    it = intent()
    d = re.pre_trade(it, pf(), MarketState(MIDS))
    tampered = it.model_copy(update={"units": 5_000_000})
    assert SIGNER.verify(d, tampered) == (False, "intent modified after risk approval")
    other = intent()
    assert not SIGNER.verify(d, other)[0]
    forged = d.model_copy(update={"approved_units": 10_000_000})
    assert not SIGNER.verify(forged, it)[0]
    assert not DecisionSigner("another-key-999").verify(d, it)[0]


def test_breach_procedure_order_and_no_liquidation_by_default():
    bus = InMemoryBus()
    alerts = []
    bus.subscribe("risk.alerts", lambda t, m: alerts.append(m))
    calls = []
    re = RiskEngine(RiskLimits(), SIGNER, bus=bus)
    re.set_hooks(reconcile=lambda r: calls.append("reconcile"), cancel_entries=lambda r: calls.append("cancel"),
                 flatten=lambda r: calls.append("flatten"))
    inc = asyncio.run(re.monitor(pf(equity=97_500), MarketState(MIDS, ts=utcnow())))
    assert re.state is RiskState.ENTRIES_BLOCKED and len(alerts) == 1
    assert inc[0]["action"].split(" > ")[:5] == ["entries_blocked", "alert_sent", "incident_recorded", "positions_reconciled", "pending_entries_cancelled"]
    assert "flatten" not in calls and "positions_held" in inc[0]["action"]
    # new entries blocked, risk-reducing still allowed
    assert not re.pre_trade(intent(), pf(equity=97_500), MarketState(MIDS)).approved
    pos = [{"symbol": "EURUSD", "units": 100_000, "avg_price": 1.1, "strategy_id": "s1"}]
    close = intent(side=Side.SELL, sl=None, tp=None, reduce_only=True)
    assert re.pre_trade(close, pf(equity=97_500, positions=pos), MarketState(MIDS)).approved


def test_flatten_only_when_policy_tested():
    calls = []
    re = RiskEngine(RiskLimits(liquidation_policy="flatten", liquidation_policy_tested=False), SIGNER)
    re.set_hooks(flatten=lambda r: calls.append("flatten"))
    asyncio.run(re.emergency_stop())
    assert calls == [] and re.state is RiskState.HALTED
    re2 = RiskEngine(RiskLimits(liquidation_policy="flatten", liquidation_policy_tested=True), SIGNER)
    re2.set_hooks(flatten=lambda r: calls.append("flatten"))
    asyncio.run(re2.emergency_stop())
    assert calls == ["flatten"]


def test_strategy_suspension_after_losses():
    re = RiskEngine(RiskLimits(), SIGNER)
    now = utcnow()
    for _ in range(6):
        re.on_trade_closed(ClosedTrade(symbol="EURUSD", strategy_id="s1", side=Side.BUY, units=1, entry_price=1, exit_price=1, opened_at=now,
                                       closed_at=now, exit_reason="sl", gross_pnl=-10, costs=0, net_pnl=-10), 100_000)
    d = re.pre_trade(intent(), pf(), MarketState(MIDS))
    assert not d.approved and any(c.name == "strategy_active" for c in d.checks if not c.passed)


def test_var_methods_and_exposures():
    R = returns(1000)
    pos = [{"symbol": "EURUSD", "units": 100_000, "avg_price": 1.1, "strategy_id": "x"}, {"symbol": "USDJPY", "units": -100_000, "avg_price": 150, "strategy_id": "x"}]
    n = position_notionals(pos, MIDS, "USD")
    assert n["EURUSD"] == pytest.approx(110_000) and n["USDJPY"] == pytest.approx(-100_000)
    ce = currency_exposure(pos, MIDS, "USD")
    assert ce["EUR"] == pytest.approx(110_000) and ce["JPY"] == pytest.approx(100_000) and ce["USD"] == pytest.approx(-210_000)  # short USDJPY is also short USD
    h, p, m = (var_cvar(n, R, 0.99, k) for k in ("historical", "parametric", "monte_carlo"))
    for v in (h, p, m):
        assert 0 < v["var"] <= v["cvar"]
    assert p["var"] == pytest.approx(h["var"], rel=0.25)  # normal data: methods agree roughly
    assert len(historical_stress(n, R)) == 9


def test_scenarios_signs():
    pos = [{"symbol": "EURUSD", "units": 100_000, "avg_price": 1.1, "strategy_id": "x"}]
    sc = scenario_shocks(pos, MIDS, "USD", DEFAULT_SCENARIOS)
    assert sc["USD +3% vs all"] < 0 < sc["USD -3% vs all"]  # long EUR loses when USD rallies
    assert sc["USD +3% vs all"] == pytest.approx(110_000 * (1 / 1.03 - 1))
