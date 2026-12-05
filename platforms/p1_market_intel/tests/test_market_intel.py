"""Platform 1 tests. Real-data tests use the user's Yahoo CSVs in data/raw/yahoo_daily
(skipped if absent). Synthetic fixtures are labelled as such and only test mechanics."""
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qcore.bus import InMemoryBus
from qcore.db import Repository, init_db, make_engine
from qcore.models import Regime
from qmarket.adapters.calendar import events_near, parse_forexfactory
from qmarket.adapters.csv_files import load_yahoo_csv, symbol_from_filename
from qmarket.adapters.dukascopy import decode_bi5, encode_bi5, hour_url, ticks_to_bars
from qmarket.adapters.oanda import parse_candles, parse_price_line
from qmarket.analytics import classify_regime, classify_regime_series, correlation_matrix, currency_strength, derive_cross_close, session_statistics
from qmarket.realtime import BarAggregator, RealtimeEngine, ReplayFeed, SpreadMonitor
from qmarket.service import MarketIntelService
from qmarket.validation import DataValidator, clean_bars

ROOT = Path(__file__).resolve().parents[3]
REAL = ROOT / "data" / "raw" / "yahoo_daily"
needs_real = pytest.mark.skipif(not REAL.exists(), reason="user CSV data not present")


@pytest.fixture()
def repo(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'m.db'}")
    init_db(eng)
    return Repository(eng)


def synthetic_m1(n=600, seed=0, symbol_spread=0.00008):
    """SYNTHETIC random-walk M1 bars for mechanics tests only."""
    idx = pd.date_range("2024-03-05 07:00", periods=n, freq="1min", tz="UTC")
    rng = np.random.default_rng(seed)
    c = 1.08 + rng.normal(0, 0.00005, n).cumsum()
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + 0.00002, "low": np.minimum(o, c) - 0.00002, "close": c, "spread": symbol_spread}, index=idx)


# ------------------------------------------------------------------ real data
@needs_real
def test_load_user_yahoo_files():
    p = REAL / "EURUSD_5Y_CLEAN.csv"
    df = load_yahoo_csv(p)
    assert symbol_from_filename(p) == "EURUSD"
    assert len(df) > 1000 and df.index.tz is not None
    assert df["volume"].isna().all()  # Yahoo FX volume=0 is stored as missing, not as data
    assert df.index.is_monotonic_increasing


@needs_real
def test_validate_and_ingest_real_folder(repo):
    svc = MarketIntelService(repo)
    reports = svc.ingest_yahoo_folder(REAL)
    assert len(reports) == 7
    for r in reports:
        assert r.passed, r.summary()  # no critical issues after cleaning
    # the snapshot-close artifact is detected and bars are rebuilt on ingestion
    q = {x["symbol"]: x for x in repo.latest_quality_reports()}
    assert q["EURUSD"]["report"]["cleaning"]["rebuilt_from_snapshots"] is True
    assert q["EURUSD"]["source"] == "yahoo_csv_rebuilt"
    inv = {x["symbol"]: x["bars"] for x in repo.bar_inventory()}
    assert inv["EURUSD"] > 1000
    snap = svc.snapshot("D1")
    assert {p["symbol"] for p in snap["pairs"]} >= {"EURUSD", "USDJPY"}
    assert all(p["spread_source"] == "assumed" for p in snap["pairs"])  # honest labelling
    assert snap["correlation"]["matrix"][0][0] == pytest.approx(1.0)
    assert len(snap["currency_strength"]) == 8  # USD EUR GBP JPY AUD CAD NZD CHF


@needs_real
def test_regime_on_real_data_has_all_states():
    df = load_yahoo_csv(REAL / "USDJPY_5Y_CLEAN.csv")
    reg = classify_regime_series(df)
    seen = set(reg.unique())
    assert {"TRENDING_UP", "TRENDING_DOWN", "RANGING"} <= seen
    st = classify_regime(df)
    assert st.regime in Regime


# ------------------------------------------------------------------ validation mechanics
def test_validator_flags_corruption():
    df = synthetic_m1(200)
    bad = df.copy()
    bad.iloc[10, bad.columns.get_loc("high")] = bad.iloc[10]["low"] - 0.01  # high < low
    bad.iloc[20, bad.columns.get_loc("close")] = -1.0
    bad = pd.concat([bad, bad.iloc[[5]]])  # duplicate
    rep = DataValidator().validate_bars(bad, "EURUSD", "M1")
    names = {c.name for c in rep.checks if not c.passed}
    assert {"duplicate_timestamps", "ohlc_consistency", "non_positive_prices", "sorted_index"} <= names
    assert not rep.passed
    cleaned, log = clean_bars(bad)
    assert DataValidator().validate_bars(cleaned, "EURUSD", "M1").passed
    assert log["duplicates_dropped"] == 1


@needs_real
def test_snapshot_artifact_detected_and_rebuild_is_causal():
    from qmarket.validation import detect_snapshot_close, rebuild_snapshot_bars

    raw = clean_bars(load_yahoo_csv(REAL / "EURUSD_5Y_CLEAN.csv"))[0]
    assert detect_snapshot_close(raw)["detected"]
    rb = rebuild_snapshot_bars(raw)
    assert not detect_snapshot_close(rb)["detected"]
    assert len(rb) == len(raw) - 1
    assert (rb["close"].iloc[:-1].to_numpy() == rb["open"].iloc[1:].to_numpy()).all()  # continuous snapshots
    assert DataValidator().validate_bars(rb, "EURUSD", "D1").passed
    assert not detect_snapshot_close(synthetic_m1(500))["detected"]  # genuine bars are not flagged


def test_validator_detects_outlier_and_stale():
    df = synthetic_m1(300)
    df.iloc[150, df.columns.get_loc("close")] *= 1.05  # 5% spike on M1
    df.iloc[150, df.columns.get_loc("high")] = df.iloc[150]["close"]
    for k in range(200, 207):
        df.iloc[k] = df.iloc[199]
    rep = DataValidator().validate_bars(df, "EURUSD", "M1")
    failed = {c.name for c in rep.checks if not c.passed}
    assert "return_outliers" in failed and "stale_prices" in failed


# ------------------------------------------------------------------ adapters (offline)
def test_dukascopy_codec_roundtrip_and_bars():
    hour = datetime(2024, 3, 5, 10, tzinfo=timezone.utc)
    ticks = pd.DataFrame({"bid": [1.08501, 1.08503, 1.08499], "ask": [1.08503, 1.08504, 1.08501],
                          "bid_volume": [1.5, 2.0, 0.75], "ask_volume": [1.0, 1.25, 2.5]},
                         index=pd.DatetimeIndex([hour + pd.Timedelta(ms) for ms in ["100ms", "61s", "62s"]]))
    payload = encode_bi5(ticks, hour, "EURUSD")
    dec = decode_bi5(payload, hour, "EURUSD")
    np.testing.assert_allclose(dec["bid"].values, ticks["bid"].values)
    assert dec.index[1] == ticks.index[1]
    assert hour_url("EURUSD", hour).endswith("/EURUSD/2024/02/05/10h_ticks.bi5")  # zero-based month
    assert decode_bi5(b"", hour, "EURUSD").empty
    bars = ticks_to_bars(dec)
    assert len(bars) == 2 and bars["volume"].tolist() == [1.0, 2.0]
    assert bars["spread"].iloc[0] == pytest.approx(0.00002)


def test_oanda_parsers_schema_fixture():
    # Schema-shaped fixture following the documented v20 candle/price formats (NOT a recorded response).
    payload = {"candles": [
        {"complete": True, "time": "2024-03-05T10:00:00.000000000Z", "volume": 42,
         "bid": {"o": "1.08500", "h": "1.08520", "l": "1.08490", "c": "1.08510"},
         "ask": {"o": "1.08510", "h": "1.08530", "l": "1.08500", "c": "1.08520"}},
        {"complete": False, "time": "2024-03-05T10:01:00.000000000Z", "volume": 3,
         "bid": {"o": "1", "h": "1", "l": "1", "c": "1"}, "ask": {"o": "1", "h": "1", "l": "1", "c": "1"}}]}
    df = parse_candles(payload)
    assert len(df) == 1 and df["spread"].iloc[0] == pytest.approx(0.0001)
    q = parse_price_line(json.dumps({"type": "PRICE", "instrument": "EUR_USD", "time": "2024-03-05T10:00:01Z",
                                     "bids": [{"price": "1.08500"}], "asks": [{"price": "1.08512"}]}))
    assert q.symbol == "EURUSD" and q.spread == pytest.approx(0.00012)
    assert parse_price_line('{"type":"HEARTBEAT","time":"2024-03-05T10:00:05Z"}') is None


def test_forexfactory_parser_and_news_window():
    items = [{"title": "Non-Farm Employment Change", "country": "USD", "date": "2024-03-08T08:30:00-05:00", "impact": "High", "forecast": "200K", "previous": "353K"},
             {"title": "Bank Holiday", "country": "JPY", "date": "2024-03-20T00:00:00-04:00", "impact": "Holiday"}]
    ev = parse_forexfactory(items)
    assert ev[0]["ts"] == datetime(2024, 3, 8, 13, 30, tzinfo=timezone.utc) and ev[0]["impact"] == "HIGH"
    near = events_near(ev, datetime(2024, 3, 8, 13, 10, tzinfo=timezone.utc), {"EUR", "USD"})
    assert len(near) == 1
    assert events_near(ev, datetime(2024, 3, 8, 15, 0, tzinfo=timezone.utc), {"USD"}) == []


# ------------------------------------------------------------------ analytics
def test_strength_correlation_cross():
    idx = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
    eu = pd.Series(np.linspace(1.0, 1.1, 60), index=idx)  # EUR strengthening
    uj = pd.Series(np.linspace(150, 140, 60), index=idx)  # JPY strengthening
    st = currency_strength({"EURUSD": eu, "USDJPY": uj}, 20).iloc[-1]
    assert st["USD"] < 0 and st["EUR"] > 0 and st["JPY"] > 0
    cm = correlation_matrix({"EURUSD": eu, "USDJPY": uj}, None)
    assert cm.shape == (2, 2)
    ej = derive_cross_close(eu, uj)
    assert ej.iloc[0] == pytest.approx(150.0)


def test_session_statistics_intraday():
    df = synthetic_m1(24 * 60)
    stats = session_statistics(df, "EURUSD")
    assert "LONDON" in stats.index or "LONDON_NY_OVERLAP" in stats.index
    assert (stats["mean_spread_pips"] > 0).all()


# ------------------------------------------------------------------ realtime
def test_bar_aggregator_and_spread_monitor():
    from qcore.models import Quote

    agg = BarAggregator("M1")
    t0 = datetime(2024, 3, 5, 10, 0, 5, tzinfo=timezone.utc)
    done = [agg.update(Quote(symbol="EURUSD", ts=t0 + pd.Timedelta(seconds=s), bid=1.1 + s * 1e-5, ask=1.1001 + s * 1e-5)) for s in (0, 20, 40, 70)]
    assert done[:3] == [None, None, None] and done[3]["ts"] == datetime(2024, 3, 5, 10, 0, tzinfo=timezone.utc)
    assert done[3]["volume"] == 3
    sm = SpreadMonitor(k=2.0)
    for i in range(50):
        sm.update(Quote(symbol="EURUSD", ts=t0, bid=1.1, ask=1.10008))
    assert not sm.latest["EURUSD"].abnormal
    assert sm.update(Quote(symbol="EURUSD", ts=t0, bid=1.1, ask=1.1005)).abnormal


def test_realtime_engine_replay_end_to_end(repo):
    df = synthetic_m1(120)
    bus = InMemoryBus()
    got = []
    bus.subscribe("bars.M1.*", lambda t, m: got.append(m))
    eng = RealtimeEngine(lambda: ReplayFeed({"EURUSD": df}, path=True).stream(), repo, bus, "M1", source="replay_synthetic")
    health = asyncio.run(eng.run())
    assert health.quotes == 120 * 4
    assert health.bars == 120
    stored = repo.load_bars("EURUSD", "M1")
    assert len(stored) == 120
    # replayed bar must reproduce the source bar's OHLC exactly
    np.testing.assert_allclose(stored["high"].values, df["high"].values, rtol=0, atol=1e-12)
    np.testing.assert_allclose(stored["close"].values, df["close"].values, rtol=0, atol=1e-12)
    assert len(got) == 120
