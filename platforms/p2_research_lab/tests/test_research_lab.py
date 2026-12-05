"""Platform 2 tests. Real-data tests use the user's Yahoo daily files; synthetic data is used
only to test mechanics (and is labelled SYNTHETIC)."""
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qcore.costs import CostModel
from qcore.db import Repository, init_db, make_engine
from qcore.models import OrderType, Side
from qmarket.adapters.csv_files import load_folder
from qmarket.validation import clean_bars, rebuild_snapshot_bars
from qresearch import ml, portfolio, stats
from qresearch.engine_event import BarContext, EntryOrder, EventBacktester, EventStrategy
from qresearch.engine_portfolio import run_portfolio
from qresearch.lab import ResearchLab, StudyConfig, compare
from qresearch.ranking import rank_strategies
from qresearch.strategies import CORE_TEN, SCALPING, STRATEGIES
from qresearch.validation import monte_carlo, pbo_cscv, research_decision, run_strategy

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[3]
REAL = ROOT / "data" / "raw" / "yahoo_daily"
needs_real = pytest.mark.skipif(not REAL.exists(), reason="user CSV data not present")


@pytest.fixture(scope="module")
def real():
    # same treatment as ingestion: clean, then rebuild snapshot-close bars (see qmarket.validation)
    return {s: rebuild_snapshot_bars(clean_bars(d)[0]) for s, d in load_folder(REAL).items()}


def synth_daily(n=400, seed=1, drift=0.0):
    """SYNTHETIC daily bars."""
    idx = pd.bdate_range("2020-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    c = 1.10 * np.exp(np.cumsum(rng.normal(drift, 0.005, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.002, "low": np.minimum(o, c) * 0.998, "close": c}, index=idx)


def synth_m1(n=3000, seed=2):
    """SYNTHETIC M1 bars with spreads (mechanics only)."""
    idx = pd.date_range("2024-03-04 00:00", periods=n, freq="1min", tz="UTC")
    rng = np.random.default_rng(seed)
    c = 1.08 + np.cumsum(rng.normal(0, 0.00008, n))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.00003, "low": np.minimum(o, c) - 0.00003, "close": c,
                         "spread": 0.00006, "volume": 50.0}, index=idx)


# ------------------------------------------------------------------ engine correctness
def test_portfolio_engine_buy_and_hold_exact():
    df = synth_daily(50)
    w = pd.DataFrame({"EURUSD": 1.0}, index=df.index)
    res = run_portfolio({"EURUSD": df}, w, "D1", CostModel(slippage_pips=0, spread_override_pips={"EURUSD": 0}), 100_000, rebalance_threshold=1e9)
    units = 100_000 / df["open"].iloc[1]
    assert res.equity.iloc[-1] == pytest.approx(100_000 + units * (df["close"].iloc[-1] - df["open"].iloc[1]), rel=1e-9)


def test_portfolio_engine_costs_exact():
    df = synth_daily(10)
    w = pd.DataFrame({"EURUSD": [1.0] * 5 + [0.0] * 5}, index=df.index)
    cm = CostModel(slippage_pips=0.0, spread_override_pips={"EURUSD": 2.0})
    zero = CostModel(slippage_pips=0.0, spread_override_pips={"EURUSD": 0.0})
    a = run_portfolio({"EURUSD": df}, w, "D1", cm, 100_000, rebalance_threshold=1e9)
    b = run_portfolio({"EURUSD": df}, w, "D1", zero, 100_000, rebalance_threshold=1e9)
    units = 100_000 / df["open"].iloc[1]
    assert b.equity.iloc[-1] - a.equity.iloc[-1] == pytest.approx(2 * units * 0.0002 / 2, rel=1e-9)  # half spread in + out
    assert len(a.trades) == 1 and a.trades[0].net_pnl == pytest.approx(a.equity.iloc[-1] - 100_000, rel=1e-9)


def test_jpy_pnl_converted_to_account_currency():
    df = synth_daily(30) * 100  # USDJPY-like level
    w = pd.DataFrame({"USDJPY": 1.0}, index=df.index)
    res = run_portfolio({"USDJPY": df}, w, "D1", CostModel(slippage_pips=0, spread_override_pips={"USDJPY": 0}), 100_000, rebalance_threshold=1e9)
    # base currency is USD: 1x weight = 100k USD of base units; JPY P&L converted at each bar's USDJPY close
    units = 100_000 * df["close"].iloc[0] / df["open"].iloc[1]
    exp = sum(units * (df["close"].iloc[i] - df["open"].iloc[i]) / df["close"].iloc[i] for i in range(1, len(df)))  # synth: open_i == close_{i-1}
    assert res.equity.iloc[-1] - 100_000 == pytest.approx(exp, rel=1e-6)


class _OneTrade(EventStrategy):
    strategy_id, timeframe = "one", "D1"

    def __init__(self, sl, tp, typ=OrderType.MARKET, price=None):
        self.sl, self.tp, self.typ, self.price, self.done = sl, tp, typ, price, False

    def on_bar(self, ctx: BarContext):
        if ctx.i == 1 and not self.done:
            self.done = True
            return [EntryOrder("EURUSD", Side.BUY, self.sl, self.tp, self.typ, self.price, risk_fraction=0.01)]
        return []


def _bars(rows):
    idx = pd.bdate_range("2024-01-01", periods=len(rows), tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def test_event_engine_take_profit_and_risk_sizing():
    df = _bars([(1.10, 1.101, 1.099, 1.10), (1.10, 1.101, 1.099, 1.10), (1.1000, 1.1010, 1.0995, 1.1005), (1.1005, 1.1060, 1.1000, 1.1050)])
    cm = CostModel(slippage_pips=0.0, spread_override_pips={"EURUSD": 0.0})
    res = EventBacktester(cm, 100_000).run(_OneTrade(sl=1.0950, tp=1.1050), {"EURUSD": df})
    t = res.trades[0]
    assert t.exit_reason == "take_profit" and t.entry_price == pytest.approx(1.1000)
    assert t.units == pytest.approx(np.floor(1000 / 0.0050))  # 1% of 100k at a 50-pip stop
    assert t.r_multiple == pytest.approx(1.0, rel=1e-3)


def test_event_engine_stop_loss_pessimistic_same_bar():
    df = _bars([(1.10, 1.101, 1.099, 1.10), (1.10, 1.101, 1.099, 1.10), (1.1000, 1.1100, 1.0900, 1.1000), (1.10, 1.10, 1.10, 1.10)])
    cm = CostModel(slippage_pips=0.0, spread_override_pips={"EURUSD": 0.0})
    res = EventBacktester(cm, 100_000).run(_OneTrade(sl=1.0950, tp=1.1050), {"EURUSD": df})
    assert res.trades[0].exit_reason == "stop_loss"
    assert res.trades[0].r_multiple == pytest.approx(-1.0, rel=1e-3)


def test_event_engine_stop_entry_triggers():
    df = _bars([(1.10, 1.101, 1.099, 1.10), (1.10, 1.101, 1.099, 1.10), (1.1000, 1.1030, 1.0995, 1.1025), (1.1025, 1.1026, 1.1024, 1.1025)])
    cm = CostModel(slippage_pips=0.0, spread_override_pips={"EURUSD": 0.0})
    res = EventBacktester(cm, 100_000).run(_OneTrade(sl=1.0980, tp=None, typ=OrderType.STOP, price=1.1020), {"EURUSD": df})
    assert res.fills[0].price == pytest.approx(1.1020)


# ------------------------------------------------------------------ no look-ahead (all strategies)
@needs_real
@pytest.mark.parametrize("sid", [s for s in CORE_TEN if STRATEGIES[s].kind == "portfolio"])
def test_portfolio_strategies_are_causal(real, sid):
    cls = STRATEGIES[sid]
    data = {s: d.iloc[:700] for s, d in real.items()}
    cut = 600
    full = cls(**cls.default_params).target_weights({s: d.copy() for s, d in data.items()})
    trunc = cls(**cls.default_params).target_weights({s: d.iloc[:cut].copy() for s, d in data.items()})
    common = trunc.index[: cut - 1]
    pd.testing.assert_frame_equal(full.loc[common, trunc.columns], trunc.loc[common], check_freq=False, atol=1e-12)


@needs_real
@pytest.mark.parametrize("sid", [s for s in CORE_TEN if STRATEGIES[s].kind == "event"])
def test_event_strategies_are_causal(real, sid):
    cls = STRATEGIES[sid]
    data = {s: d.iloc[:600] for s, d in real.items() if s in ("EURUSD", "USDJPY")}
    bt = EventBacktester(CostModel(), 100_000)
    full = bt.run(cls(timeframe="D1"), data)
    trunc = bt.run(cls(timeframe="D1"), {s: d.iloc[:500] for s, d in data.items()})
    np.testing.assert_allclose(full.equity.iloc[:498].to_numpy(), trunc.equity.iloc[:498].to_numpy(), rtol=1e-10)


# ------------------------------------------------------------------ all strategies run on real data
@needs_real
@pytest.mark.parametrize("sid", CORE_TEN)
def test_core_strategies_run_on_real_data(real, sid):
    cls = STRATEGIES[sid]
    res = run_strategy(cls, cls.default_params, real, "D1", CostModel())
    assert np.isfinite(res.equity).all() and res.equity.iloc[0] == 100_000
    assert res.report.total_costs >= 0


@pytest.mark.parametrize("sid", SCALPING)
def test_scalping_strategies_mechanics_on_synthetic_m1(sid):
    cls = STRATEGIES[sid]
    data = {"EURUSD": synth_m1(4000)}
    res = EventBacktester(CostModel(), 100_000).run(cls(timeframe="M1"), data)
    assert np.isfinite(res.equity).all()
    # spread filter: with spreads far above the limit there must be no trades
    wide = {"EURUSD": synth_m1(4000).assign(spread=0.0010)}
    res2 = EventBacktester(CostModel(), 100_000).run(cls(timeframe="M1"), wide)
    assert len(res2.trades) == 0


def test_lab_refuses_scalping_on_daily():
    s = ResearchLab().study("scalp_momentum_burst", {"EURUSD": synth_daily(300)}, StudyConfig(timeframe="D1"))
    assert s["decision"] == "NOT_RUN"


# ------------------------------------------------------------------ validation tooling
def test_pbo_on_pure_noise_is_high():
    rng = np.random.default_rng(0)
    M = pd.DataFrame(rng.normal(0, 0.01, (1000, 20)))
    assert pbo_cscv(M, 10)["pbo"] > 0.3


def test_pbo_with_genuine_edge_is_low():
    rng = np.random.default_rng(1)
    M = pd.DataFrame(rng.normal(0, 0.01, (1000, 10)))
    M[0] += 0.003  # one config with a real, persistent edge
    assert pbo_cscv(M, 10)["pbo"] < 0.1


def test_monte_carlo_shapes():
    r = pd.Series(np.random.default_rng(0).normal(0.0003, 0.01, 500))
    mc = monte_carlo(r, 300)
    assert mc["max_drawdown"]["p05"] <= mc["max_drawdown"]["p50"] <= 0
    assert 0 <= mc["prob_loss"] <= 1


def test_decision_rejects_weak_strategy():
    s = {"out_of_sample": {"sharpe": -0.4, "n_trades": 100}, "walk_forward": {"pct_positive_folds": 0.25},
         "overfitting": {"pbo": 0.8, "dsr": 0.1}, "robustness": {"spread_x2": {"sharpe": -1}}, "monte_carlo": {}}
    d, reasons = research_decision(s)
    assert d == "REJECT" and any(r.startswith("FAIL") for r in reasons)


# ------------------------------------------------------------------ full study pipeline (real data)
@needs_real
def test_full_study_pipeline_and_persistence(real, tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'r.db'}")
    init_db(eng)
    repo = Repository(eng)
    lab = ResearchLab(repo, tmp_path / "reports")
    from qmarket.analytics import classify_regime_series

    regimes = classify_regime_series(real["EURUSD"])
    s = lab.study("ma_crossover", real, StudyConfig(wf_folds=3, mc_sims=200), "yahoo_csv", regimes)
    assert s["decision"] in ("REJECT", "INCONCLUSIVE", "CANDIDATE_FOR_PAPER_TRADING")
    assert s["walk_forward"] and "folds" in s["walk_forward"]
    assert s["overfitting"]["n_trials"] >= 5 and s["assumed_spread"] is True
    assert (tmp_path / "reports" / "ma_crossover.md").read_text().startswith("# Strategy research report")
    assert repo.backtest_runs()[0]["strategy_id"] == "ma_crossover"
    s2 = lab.study("stat_arb", real, StudyConfig(run_walk_forward=False, mc_sims=100), "yahoo_csv")
    assert not compare([s, s2]).empty
    assert len(rank_strategies([s, s2])) == 2
    # reproducibility: same data + same code => same numbers
    s3 = lab.study("ma_crossover", real, StudyConfig(wf_folds=3, mc_sims=200), "yahoo_csv", regimes)
    assert s3["out_of_sample"] == s["out_of_sample"] and s3["data_hash"] == s["data_hash"]


# ------------------------------------------------------------------ statistics / portfolio / ML
def test_garch_recovers_parameters_on_simulated_process():
    rng = np.random.default_rng(3)
    w, a, b, n = 0.02, 0.08, 0.90, 4000
    x, s2 = np.empty(n), np.empty(n)
    s2[0] = w / (1 - a - b)
    x[0] = rng.normal() * np.sqrt(s2[0])
    for t in range(1, n):
        s2[t] = w + a * x[t - 1] ** 2 + b * s2[t - 1]
        x[t] = rng.normal() * np.sqrt(s2[t])
    g = stats.garch11(pd.Series(x / 100), scale=100)
    assert g["alpha"] == pytest.approx(a, abs=0.04) and g["beta"] == pytest.approx(b, abs=0.05)


@needs_real
def test_statistical_diagnostics_real(real):
    d = stats.full_diagnostics(real["EURUSD"]["close"])
    assert d["return_stationarity"]["adf_p"] < 0.05  # returns are stationary
    c = stats.cointegration(real["AUDUSD"]["close"], real["NZDUSD"]["close"])
    assert "p_value" in c and 0 <= c["p_value"] <= 1


def test_portfolio_construction():
    rng = np.random.default_rng(0)
    R = pd.DataFrame(rng.normal(0, [0.01, 0.02, 0.005], (500, 3)), columns=list("abc"))
    cov = R.cov()
    rp = portfolio.risk_parity(cov)
    rc = portfolio.risk_contributions(rp, cov)
    assert np.allclose(rc.values, 1 / 3, atol=0.01) and rp.sum() == pytest.approx(1)
    mv = portfolio.min_variance(cov)
    assert mv["c"] == mv.max()  # lowest-vol asset dominates
    assert set(portfolio.correlation_clusters(R).values()) <= {1, 2, 3}


@needs_real
def test_ml_framework_runs_with_purged_cv(real):
    folds = ml.purged_walk_forward(1000, 5, 300, embargo=5)
    for f in folds:
        assert f.train.max() < f.test.min() - 4  # embargo respected
    res = ml.evaluate_models(real["EURUSD"], cost_per_turn=0.0001, models=["logistic_ridge", "random_forest"])
    assert {"baseline_long", "logistic_ridge", "random_forest"} <= set(res.index)
    assert set(res["verdict"]) <= {"BASELINE", "RETAIN", "REJECT", "SUSPICIOUS_CHECK_LEAKAGE"}
    assert "SUSPICIOUS_CHECK_LEAKAGE" not in set(res["verdict"])  # leakage removed by the rebuild
    q = ml.q_learning_trader(real["EURUSD"], 0.0001, episodes=3)
    assert q["verdict"] in ("RETAIN", "REJECT")
