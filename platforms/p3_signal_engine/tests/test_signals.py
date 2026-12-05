"""Platform 3 tests (real daily data where available; synthetic fixtures for mechanics)."""
import asyncio
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qcore.models import Direction, SignalGrade
from qmarket.adapters.csv_files import load_folder
from qmarket.validation import clean_bars, rebuild_snapshot_bars
from qsignals.engines import Candidate, MeanReversionEngine
from qsignals.evaluation import calibrate, evaluate_outcome, stats_rows
from qsignals.features import build_mtf
from qsignals.notrade import NoTradeConfig, NoTradeEngine
from qsignals.runtime import SignalRuntime
from qsignals.service import SignalConfig, SignalService, StatsProvider

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[3]
REAL = ROOT / "data" / "raw" / "yahoo_daily"
needs_real = pytest.mark.skipif(not REAL.exists(), reason="user CSV data not present")


@pytest.fixture(scope="module")
def eurusd():
    return rebuild_snapshot_bars(clean_bars(load_folder(REAL)["EURUSD"])[0])


def synth_m1(n=3000, seed=0, spread=0.00008):
    """SYNTHETIC M1 bars (mechanics only)."""
    idx = pd.date_range("2024-03-04 06:00", periods=n, freq="1min", tz="UTC")
    rng = np.random.default_rng(seed)
    c = 1.08 + np.cumsum(rng.normal(0, 0.00007, n))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 3e-5, "low": np.minimum(o, c) - 3e-5, "close": c, "spread": spread}, index=idx)


def test_mtf_features_have_no_lookahead():
    df = synth_m1(2000)
    full = build_mtf(df, "scalping")
    part = build_mtf(df.iloc[:1500], "scalping")
    cols = [c for c in part.columns if c != "regime" and not c.endswith("_regime")]
    a, b = full.loc[part.index[:1499], cols], part.iloc[:1499][cols]
    pd.testing.assert_frame_equal(a, b, check_freq=False)
    assert (full["regime"].iloc[:1499] == part["regime"].iloc[:1499]).all()


@needs_real
def test_swing_mtf_weekly_alignment_causal(eurusd):
    full = build_mtf(eurusd, "swing")
    part = build_mtf(eurusd.iloc[:900], "swing")
    pd.testing.assert_series_equal(full["W1_slope"].iloc[:899], part["W1_slope"].iloc[:899], check_freq=False)


def test_outcome_evaluation_pessimistic_and_spread():
    idx = pd.date_range("2024-03-05 10:00", periods=4, freq="1min", tz="UTC")
    F = pd.DataFrame({"open": [1.1, 1.1, 1.1, 1.1], "high": [1.1, 1.1030, 1.1, 1.1], "low": [1.1, 1.0970, 1.1, 1.1], "close": [1.1] * 4}, index=idx)
    c = Candidate("x", Direction.BUY, 1.1, 1.0980, 1.1020, 0.5, ())
    o = evaluate_outcome(c, "EURUSD", F, 0, 1.0, 5)
    assert o.result == "SL" and o.r < -1.0  # both hit -> SL; spread makes it worse than -1R


def test_notrade_blocks_on_spread_news_session_and_risk():
    df = synth_m1(1500)
    F = build_mtf(df, "scalping")
    nt = NoTradeEngine(NoTradeConfig(min_history=100))
    i = len(F) - 1
    ts = F.index[i].to_pydatetime() + timedelta(minutes=1)
    v = nt.check("EURUSD", F, i, ts, "M1", spread_pips=5.0)
    assert v.blocked and any("spread" in r for r in v.reasons)
    ev = [{"ts": ts + timedelta(minutes=10), "currency": "USD", "title": "CPI", "impact": "HIGH"}]
    v2 = nt.check("EURUSD", F, i, ts, "M1", spread_pips=0.8, events=ev)
    assert any("news" in r for r in v2.reasons)
    v3 = nt.check("EURUSD", F, i, ts, "M1", spread_pips=0.8, risk_blocked=True)
    assert any("risk engine" in r for r in v3.reasons)
    # Saturday -> market closed
    sat = df.copy()
    sat.index = sat.index + pd.Timedelta(days=4)  # Mon 4 Mar + 4d = Fri/Sat window
    Fs = build_mtf(sat, "scalping")
    v4 = nt.check("EURUSD", Fs, len(Fs) - 1, None, "M1", 0.8)
    assert any("closed" in r or "session" in r for r in v4.reasons)


def test_no_trade_signal_is_wait_with_reasons():
    df = synth_m1(1500, spread=0.0006)  # 6-pip spread
    svc = SignalService(cfg=SignalConfig(profile="scalping"), notrade=NoTradeEngine(NoTradeConfig(min_history=100)))
    s = svc.latest("EURUSD", df)
    assert s.direction is Direction.WAIT and s.grade is SignalGrade.NO_TRADE and s.no_trade_reasons


def test_unvalidated_engine_is_capped_at_weak():
    svc = SignalService(cfg=SignalConfig(profile="swing"))
    c = Candidate("eng_x", Direction.BUY, 1.1, 1.09, 1.12, 1.0, ())
    g, why = svc._grade(c, 95.0, None, "RANGING")
    assert g is SignalGrade.WEAK and "not yet validated" in why
    g2, _ = svc._grade(c, 95.0, {"validated": True, "n_trades": 80, "expectancy_r": 0.3, "by_regime": {}}, "RANGING")
    assert g2 is SignalGrade.STRONG
    bad = Candidate("eng_x", Direction.BUY, 1.1, 1.09, 1.105, 1.0, ())
    assert svc._grade(bad, 95.0, None, "RANGING")[0] is SignalGrade.INVALID  # R:R 0.5


@needs_real
def test_calibration_and_signal_fields_on_real_data(eurusd):
    svc = SignalService(cfg=SignalConfig(profile="swing"))
    F = svc.features(eurusd)
    split = int(len(F) * 0.7)
    from qcore.instruments import REGISTRY

    cal = calibrate(svc.engines, "EURUSD", F, svc.htfs, 260, split, REGISTRY.get("EURUSD").assumed_spread_pips, 20, svc.notrade, "D1")
    assert "consensus_2plus" in cal and sum(v.get("n_trades", 0) for v in cal.values()) > 50
    svc.stats = StatsProvider.from_rows(stats_rows(cal, "EURUSD", "D1"))
    sigs = [svc.generate_at("EURUSD", F, i) for i in range(split, len(F))]
    acted = [s for s in sigs if s.direction is not Direction.WAIT]
    waits = [s for s in sigs if s.direction is Direction.WAIT]
    assert acted and waits  # the engine both trades and abstains
    s = acted[0]
    for f in ("entry", "stop_loss", "take_profit", "risk_reward", "confidence_score", "regime", "volatility", "spread_pips",
              "session", "strategy_id", "ts", "expires_at", "explanation"):
        assert getattr(s, f) is not None, f
    assert s.expires_at > s.ts
    assert "not a probability" in s.justification["confidence_score_note"]
    assert all(x.grade is not SignalGrade.STRONG or x.empirical_sample_size for x in sigs)  # STRONG requires stats


def test_runtime_streams_bars_and_persists(tmp_path):
    from qcore.audit import AuditTrail
    from qcore.bus import InMemoryBus
    from qcore.db import Repository, init_db, make_engine

    eng = make_engine(f"sqlite:///{tmp_path/'s.db'}")
    init_db(eng)
    repo = Repository(eng)
    bus = InMemoryBus()
    got = []
    bus.subscribe("signals", lambda t, m: got.append(m))
    svc = SignalService(cfg=SignalConfig(profile="scalping"), notrade=NoTradeEngine(NoTradeConfig(min_history=50)))
    rt = SignalRuntime(svc, repo, bus, AuditTrail(repo), window=400)
    df = synth_m1(700)
    rt.seed("EURUSD", df.iloc[:400])

    async def go():
        for ts, r in df.iloc[400:420].iterrows():
            await rt.on_bar("EURUSD", {"ts": ts, "open": r.open, "high": r.high, "low": r.low, "close": r.close, "spread": r.spread})

    asyncio.run(go())
    assert len(got) == 20 and len(repo.recent_signals()) == 20
    sid = got[-1]["signal_id"]
    assert AuditTrail(repo).trail(sid)[0]["event_type"] == "signal_generated"
