"""Unit tests for the shared core. Synthetic numbers here are hand-built test fixtures,
not market data."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from qcore.audit import AuditTrail
from qcore.costs import CostModel
from qcore.db import Repository, init_db, make_engine
from qcore.fillsim import BarPx, FillSimulator
from qcore.fx import conversion_rate, pip_value, units_for_risk
from qcore.indicators import atr, donchian, rsi
from qcore.instruments import REGISTRY, normalize_symbol
from qcore.ledger import Ledger
from qcore.metrics import deflated_sharpe_ratio, max_drawdown, performance_report, wilson_interval
from qcore.models import Fill, OrderIntent, Position, Side
from qcore.timeutil import fx_market_open, resample_ohlc, session_label

T0 = datetime(2024, 3, 6, 14, 0, tzinfo=timezone.utc)
MIDS = {"EURUSD": 1.10, "USDJPY": 150.0, "GBPUSD": 1.25, "USDCAD": 1.35}


def test_normalize_symbol():
    for s in ["EUR/USD", "eur_usd", "EUR.USD", "EURUSD=X"]:
        assert normalize_symbol(s) == "EURUSD"


def test_instrument_pips():
    eu, uj = REGISTRY.get("EURUSD"), REGISTRY.get("USDJPY")
    assert eu.pip_size == 0.0001 and uj.pip_size == 0.01
    assert eu.to_pips(0.0015) == pytest.approx(15)
    assert eu.oanda == "EUR_USD" and eu.ibkr == "EUR.USD"


def test_conversion_rates():
    assert conversion_rate("USD", "USD", MIDS) == 1
    assert conversion_rate("JPY", "USD", MIDS) == pytest.approx(1 / 150)
    assert conversion_rate("USD", "CAD", MIDS) == pytest.approx(1.35)
    assert conversion_rate("EUR", "CAD", MIDS) == pytest.approx(1.10 * 1.35)  # USD bridge
    with pytest.raises(Exception):
        conversion_rate("NOK", "USD", MIDS)


def test_pip_value_and_sizing():
    eu, uj = REGISTRY.get("EURUSD"), REGISTRY.get("USDJPY")
    assert pip_value(eu, 100_000, "USD", MIDS) == pytest.approx(10.0)
    assert pip_value(uj, 100_000, "USD", MIDS) == pytest.approx(1000 / 150)
    # risk 500 USD with a 25-pip stop on EURUSD -> 200k units
    assert units_for_risk(eu, 500, 0.0025, "USD", MIDS) == pytest.approx(200_000)


def test_fill_sim_conservative_both_hit():
    eu = REGISTRY.get("EURUSD")
    fs = FillSimulator(CostModel(slippage_pips=0.0))
    pos = Position(symbol="EURUSD", strategy_id="t", units=1000, avg_price=1.1000, stop_loss=1.0980, take_profit=1.1020, opened_at=T0)
    hit = fs.check_exit_bar(eu, pos, BarPx(1.1000, 1.1030, 1.0970, 1.1000, spread_pips=0.0))
    assert hit is not None and hit.reason == "stop_loss"  # pessimistic tie-break


def test_fill_sim_gap_through_stop():
    eu = REGISTRY.get("EURUSD")
    fs = FillSimulator(CostModel(slippage_pips=0.0))
    pos = Position(symbol="EURUSD", strategy_id="t", units=-1000, avg_price=1.1000, stop_loss=1.1020, opened_at=T0)
    hit = fs.check_exit_bar(eu, pos, BarPx(1.1050, 1.1060, 1.1040, 1.1055, spread_pips=1.0))
    assert hit.reason == "stop_loss_gap" and hit.price == pytest.approx(1.10505)


def test_market_fill_includes_half_spread_and_slippage():
    eu = REGISTRY.get("EURUSD")
    fs = FillSimulator(CostModel(slippage_pips=0.2))
    px, touch = fs.market_fill_price(eu, Side.BUY, 1.1000, spread_pips=1.0)
    assert touch == pytest.approx(1.10005) and px == pytest.approx(1.10007)


def test_ledger_round_trip_usd_and_jpy():
    led = Ledger(10_000, "USD")
    cm = CostModel(commission_per_million=20, min_commission=2)
    led.apply_fill(Fill(order_id="o1", symbol="EURUSD", side=Side.BUY, units=100_000, price=1.1000, ts=T0), "s", MIDS, cm, 1.0, initial_risk=200)
    tr = led.apply_fill(Fill(order_id="o2", symbol="EURUSD", side=Side.SELL, units=100_000, price=1.1020, ts=T0), "s", MIDS, cm, 1.0)
    assert tr.gross_pnl == pytest.approx(200.0)
    assert tr.net_pnl == pytest.approx(200 - 2.2 - 2.204, abs=1e-6)
    assert led.balance == pytest.approx(10_000 + tr.net_pnl)
    assert tr.r_multiple == pytest.approx(tr.net_pnl / 200)
    led.apply_fill(Fill(order_id="o3", symbol="USDJPY", side=Side.SELL, units=10_000, price=150.00, ts=T0), "s", MIDS, CostModel(), 1.0)
    tr2 = led.apply_fill(Fill(order_id="o4", symbol="USDJPY", side=Side.BUY, units=10_000, price=149.00, ts=T0), "s", MIDS, CostModel(), 1.0)
    assert tr2.gross_pnl == pytest.approx(10_000 * 1.0 / 150)


def test_ledger_partial_and_flip():
    led = Ledger(10_000, "USD")
    cm = CostModel()
    led.apply_fill(Fill(order_id="a", symbol="EURUSD", side=Side.BUY, units=2000, price=1.1, ts=T0), "s", MIDS, cm, 0)
    led.apply_fill(Fill(order_id="b", symbol="EURUSD", side=Side.SELL, units=1000, price=1.2, ts=T0), "s", MIDS, cm, 0)
    assert led.position("EURUSD", "s").units == pytest.approx(1000)
    led.apply_fill(Fill(order_id="c", symbol="EURUSD", side=Side.SELL, units=3000, price=1.2, ts=T0), "s", MIDS, cm, 0)
    assert led.position("EURUSD", "s").units == pytest.approx(-2000)
    assert len(led.closed) == 2


def test_metrics_basic():
    eq = pd.Series([100, 110, 99, 120.0], index=pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC"))
    mdd, dur = max_drawdown(eq)
    assert mdd == pytest.approx(99 / 110 - 1) and dur == 1
    rep = performance_report(eq, 260)
    assert rep.total_return == pytest.approx(0.2)
    lo, hi = wilson_interval(55, 100)
    assert lo < 0.55 < hi


def test_dsr_penalises_many_trials():
    rng = np.random.default_rng(0)
    r = rng.normal(0.0005, 0.01, 1000)
    assert deflated_sharpe_ratio(r, n_trials=1) > deflated_sharpe_ratio(r, n_trials=500)


def test_indicators_are_causal():
    idx = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
    rng = np.random.default_rng(1)
    c = pd.Series(1.1 + rng.normal(0, 0.001, 60).cumsum(), index=idx)
    df = pd.DataFrame({"open": c, "high": c + 0.001, "low": c - 0.001, "close": c})
    full = atr(df, 14)
    trunc = atr(df.iloc[:40], 14)
    pd.testing.assert_series_equal(full.iloc[:40], trunc)
    hi, _ = donchian(df, 10)
    assert hi.iloc[20] == df["high"].iloc[10:20].max()
    assert rsi(c, 14).dropna().between(0, 100).all()


def test_sessions_and_market_hours():
    assert session_label(datetime(2024, 7, 10, 13, 0, tzinfo=timezone.utc)) == "LONDON_NY_OVERLAP"
    assert session_label(datetime(2024, 7, 10, 2, 0, tzinfo=timezone.utc)) == "ASIA"
    assert not fx_market_open(datetime(2024, 7, 13, 12, 0, tzinfo=timezone.utc))  # Saturday
    assert fx_market_open(datetime(2024, 7, 14, 22, 0, tzinfo=timezone.utc))  # Sunday 18:00 NY


def test_resample_no_lookahead():
    idx = pd.date_range("2024-01-02 00:00", periods=10, freq="1min", tz="UTC")
    df = pd.DataFrame({"open": range(10), "high": range(1, 11), "low": range(10), "close": range(10)}, index=idx, dtype=float)
    m5 = resample_ohlc(df, "M5")
    assert list(m5["open"]) == [0, 5] and list(m5["close"]) == [4, 9] and m5.index[0] == idx[0]


def test_intent_hash_stable():
    a = OrderIntent(strategy_id="s", symbol="EURUSD", side=Side.BUY, units=1000)
    b = a.model_copy()
    assert a.content_hash() == b.content_hash()
    b.units = 2000
    assert a.content_hash() != b.content_hash()


@pytest.fixture()
def repo(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'t.db'}")
    init_db(eng)
    return Repository(eng)


def test_repo_bars_roundtrip_and_upsert(repo):
    idx = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
    df = pd.DataFrame({"open": 1.0, "high": 1.1, "low": 0.9, "close": [1.0, 1.01, 1.02, 1.03, 1.04]}, index=idx)
    assert repo.upsert_bars("EURUSD", "D1", df, "test") == 5
    df2 = df.copy()
    df2["close"] = 2.0
    repo.upsert_bars("EURUSD", "D1", df2, "test")
    out = repo.load_bars("EURUSD", "D1")
    assert len(out) == 5 and (out["close"] == 2.0).all() and str(out.index.tz) == "UTC"


def test_audit_chain_detects_tampering(repo, tmp_path):
    from qcore.db.schema import AuditRow

    at = AuditTrail(repo, tmp_path / "audit.jsonl")
    for i in range(5):
        at.record("test", {"i": i}, correlation_id="c1")
    ok, n, _ = at.verify_chain()
    assert ok and n == 5
    assert len(at.trail("c1")) == 5
    with repo.Session.begin() as s:
        row = s.get(AuditRow, 3)
        row.payload = {"i": 999}
    ok, _, bad = at.verify_chain()
    assert not ok and bad == "3"
