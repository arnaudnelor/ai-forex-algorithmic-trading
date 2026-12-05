"""Platform 7 tests. Provider payloads are SCHEMA FIXTURES shaped like each documented API
(not recorded responses); multi-asset market series below are SYNTHETIC and only test mechanics."""
import json
from datetime import date
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pytest

from qmulti import futures as fut
from qmulti.metrics import daily_metrics, macd
from qmulti.providers import (BinanceProvider, CacheProvider, FrankfurterProvider, ProviderChain, StooqProvider, YahooProvider,
                              parse_binance_klines, parse_frankfurter, parse_stooq_csv, parse_yahoo_chart)
from qmulti.ranking import PROFILES, direction_of, score_instrument
from qmulti.scan import run_scan
from qmulti.universe import Asset, load_universe

ROOT = Path(__file__).resolve().parents[3]


def synth(n=700, drift=0.0004, vol=0.012, seed=0, start=100.0, volume=True):
    """SYNTHETIC daily OHLCV (mechanics only)."""
    idx = pd.bdate_range("2023-01-02", periods=n, tz="UTC")
    rng = np.random.default_rng(seed)
    c = start * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    o = np.r_[c[0], c[:-1]] * (1 + rng.normal(0, vol / 4, n))
    hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, vol / 2, n)))
    lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, vol / 2, n)))
    return pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c, "volume": rng.integers(1e6, 5e6, n).astype(float) if volume else np.nan}, index=idx)


def yahoo_fixture(df: pd.DataFrame, tz="America/New_York") -> dict:
    ts = [int((d + pd.Timedelta(hours=14, minutes=30)).timestamp()) for d in df.index]
    return {"chart": {"error": None, "result": [{"meta": {"currency": "USD", "symbol": "X", "exchangeTimezoneName": tz, "regularMarketPrice": float(df.close.iloc[-1]),
                                                           "exchangeDataDelayedBy": 0},
                                                  "timestamp": ts, "indicators": {"quote": [{k: [None if v != v else float(v) for v in df[k]] for k in ("open", "high", "low", "close", "volume")}]}}]}}


class FakeProvider:
    def __init__(self, name, data):
        self.name, self.data = name, data

    def daily(self, a, years=5):
        if self.data is None:
            raise RuntimeError("down")
        from qmulti.providers import Bars

        d = self.data.get(a.id)
        return None if d is None else Bars(d, self.name, "delayed", "2026-12-05T00:00:00+00:00")


# ------------------------------------------------------------------ universe & parsers
def test_universe_loads_all_classes():
    u = load_universe()
    classes = {a.asset_class for a in u}
    assert classes == {"forex", "stock", "index", "commodity", "futures", "crypto"} and len(u) >= 100
    assert {"NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "TSLA", "AMD", "AVGO", "JPM"} <= {a.id for a in u}
    assert len(load_universe(extra_ids=["SHOP", "^VIX"])) == len(u) + 2  # dynamic expansion


def test_yahoo_parser_and_nulls():
    df = synth(30)
    fx = yahoo_fixture(df)
    fx["chart"]["result"][0]["indicators"]["quote"][0]["close"][5] = None  # missing print -> dropped, never interpolated
    out, meta = parse_yahoo_chart(fx)
    assert len(out) == 29 and meta["currency"] == "USD"
    assert out.index[0] == df.index[0]  # stamped at the exchange-local trading date
    with pytest.raises(ValueError):
        parse_yahoo_chart({"chart": {"error": {"code": "Not Found"}, "result": None}})


def test_other_parsers():
    s = parse_stooq_csv("Date,Open,High,Low,Close,Volume\n2026-12-01,10,11,9,10.5,100\n2026-12-02,10.5,12,10,11,200\n")
    assert list(s["close"]) == [10.5, 11.0]
    with pytest.raises(ValueError):
        parse_stooq_csv("No data")
    b = parse_binance_klines([[1764547200000, "90000", "91000", "89000", "90500", "123.4", 0, 0, 0, 0, 0, 0]])
    assert b["close"].iloc[0] == 90500 and str(b.index[0].date()) == "2025-12-01"
    f = parse_frankfurter({"rates": {"2026-12-01": {"USD": 1.05}, "2026-12-02": {"USD": 1.06}}}, "EUR", "USD")
    assert f.attrs["close_only"] and (f["high"] == f["low"]).all()


def test_providers_over_http_mock_transport():
    df = synth(80)
    yf = yahoo_fixture(df)

    def handler(req: httpx.Request):
        if "finance.yahoo" in req.url.host:
            return httpx.Response(200, json=yf)
        if "stooq" in req.url.host:
            return httpx.Response(200, text="Date,Open,High,Low,Close,Volume\n2026-12-01,1,1,1,1,1\n")
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    a = Asset("AAPL", "Apple", "stock", "AAPL", stooq="aapl.us")
    assert len(YahooProvider(client).daily(a).df) == 80
    assert len(StooqProvider(client).daily(a).df) == 1
    with pytest.raises(Exception):
        FrankfurterProvider(client).daily(Asset("EURUSD", "EUR/USD", "forex", "EURUSD=X"))


def test_failover_chain_and_cache(tmp_path):
    a = Asset("AAPL", "Apple", "stock", "AAPL")
    good = synth(300)
    chain = ProviderChain([FakeProvider("yahoo", None), FakeProvider("stooq", {"AAPL": good})])
    bars, rep = chain.daily(a)
    assert rep.used == "stooq" and rep.attempts[0]["status"] == "error"
    # every provider down -> cache from a previous scan keeps the app usable
    run_scan(tmp_path, [a], chain, intraday=False, with_history=False, today=date(2026, 12, 4))
    dead = ProviderChain([FakeProvider("yahoo", None), CacheProvider(tmp_path / "bars" / "D1")])
    snap = run_scan(tmp_path, [a], dead, intraday=False, with_history=False, today=date(2026, 12, 5))
    assert snap["counts"]["with_data"] == 1 and snap["instruments"][0]["data_status"]["provider"].startswith("cache")
    assert snap["instruments"][0]["ranking"]["swing"]["reliability"] != "High"


# ------------------------------------------------------------------ indicators & metrics
def test_metrics_values():
    df = synth(600)
    m = daily_metrics(df, "stock")
    c = df["close"]
    assert m["price"] == pytest.approx(c.iloc[-1])
    assert m["chg_21d"] == pytest.approx(c.iloc[-1] / c.iloc[-22] - 1)
    line, sig, hist = macd(c)
    ref = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    assert m["macd"] == pytest.approx(ref.iloc[-1]) and m["macd_hist"] == pytest.approx((ref - ref.ewm(span=9, adjust=False).mean()).iloc[-1])
    assert m["sma200"] == pytest.approx(c.iloc[-200:].mean())
    assert 0 <= m["rsi14"] <= 100 and m["max_drawdown_252d"] <= 0
    assert m["avg_dollar_volume_20d"] == pytest.approx((df.volume * c).iloc[-20:].mean())


def test_roll_days_excluded_from_volatility():
    df = synth(400, vol=0.005)
    roll_day = df.index[390]  # inside the 20-day window
    df.loc[roll_day:, ["open", "high", "low", "close"]] *= 1.08  # 8% contract-switch jump
    with_jump = daily_metrics(df, "futures")
    without = daily_metrics(df, "futures", {roll_day})
    assert without["vol_20d"] < with_jump["vol_20d"] * 0.6


# ------------------------------------------------------------------ futures calendar
def test_futures_calendar_known_dates():
    es = fut.contracts("ES", date(2026, 12, 5), 2)
    assert es[0]["code"] == "ESZ26" and es[0]["last_trade"] == "2026-12-18"  # 3rd Friday of Dec 2026
    assert es[1]["code"] == "ESH27" and es[1]["last_trade"] == "2027-03-19"
    cl = fut.contracts("CL", date(2026, 12, 5), 1)[0]
    assert cl["code"] == "CLF27" and cl["last_trade"] == "2026-12-21"  # 25 Dec 2026 is a holiday -> 4 bdays before (CME rule)
    info = fut.roll_info("ES", date(2026, 12, 14))
    assert info["in_roll_window"] and info["recommended_active"]["code"] == "ESH27"


# ------------------------------------------------------------------ ranking
def test_ranking_reproducible_and_directional():
    up = synth(700, drift=0.003, vol=0.006, seed=1)
    down = synth(700, drift=-0.003, vol=0.006, seed=2)
    a = Asset("UP", "Up", "stock", "UP")
    mu, md = daily_metrics(up, "stock"), daily_metrics(down, "stock")
    s1 = score_instrument(a, mu, "swing", 0.9, None, 2.0, {"provider": "yahoo"})
    s2 = score_instrument(a, mu, "swing", 0.9, None, 2.0, {"provider": "yahoo"})
    assert vars(s1) == vars(s2)  # same input -> identical output
    assert direction_of(mu)[0] == 1 and direction_of(md)[0] == -1
    assert s1.why_high and isinstance(s1.why_low, list)
    for p in PROFILES:
        assert 0 <= score_instrument(a, mu, p, 0.5, None, 1.5, {"provider": "yahoo"}).score <= 100


def test_overextension_penalised():
    df = synth(600, drift=0.0005, seed=3)
    df.iloc[-6:, df.columns.get_loc("close")] *= np.linspace(1.03, 1.25, 6)  # parabolic last week
    df["high"] = df[["open", "high", "close"]].max(axis=1)
    m = daily_metrics(df, "stock")
    r = score_instrument(Asset("X", "X", "stock", "X"), m, "swing", 0.99, None, 2.0, {"provider": "yahoo"})
    assert any("chase" in p or "stretched" in p or "abnormal" in p for p in r.penalties)


def test_full_scan_multiasset_snapshots_and_archive(tmp_path):
    assets = [Asset("AAA", "Alpha", "stock", "AAA", sector="Technology", cost_bps=3), Asset("BBB", "Beta", "stock", "BBB", cost_bps=3),
              Asset("EURUSD", "EUR/USD", "forex", "EURUSD=X", subclass="major", cost_bps=0.8),
              Asset("GC", "Gold", "commodity", "GC=F", subclass="metal", futures_root="GC", cost_bps=2),
              Asset("IDX_GSPC", "S&P 500", "index", "^GSPC"), Asset("BTC", "Bitcoin", "crypto", "BTC-USD", cost_bps=8)]
    data = {"AAA": synth(700, 0.0012, seed=4), "BBB": synth(700, -0.0008, seed=5), "EURUSD": synth(700, 0.0002, 0.005, 6, 1.1, False),
            "GC": synth(700, 0.0009, 0.01, 7, 2000), "IDX_GSPC": synth(700, 0.0005, 0.009, 8, 5000), "BTC": synth(700, 0.001, 0.03, 9, 50000)}
    chain = ProviderChain([FakeProvider("yahoo", data)])
    s1 = run_scan(tmp_path, assets, chain, intraday=False, today=date(2026, 12, 3))
    first_bytes = (tmp_path / "snapshots" / "2026-12-03.json").read_bytes()
    s2 = run_scan(tmp_path, assets, chain, intraday=False, today=date(2026, 12, 4))
    assert (tmp_path / "snapshots" / "2026-12-03.json").read_bytes() == first_bytes  # history never overwritten
    assert s1["content_hash"] == s2["content_hash"]  # reproducible ranking for identical data
    assert s2["changes"]["swing"]["available"] and s2["changes"]["swing"]["previous_as_of"] == s1["as_of"]
    hist = json.loads((tmp_path / "rank_history.json").read_text())
    assert set(hist["days"]) == {"2026-12-03", "2026-12-04"}
    assert {g["group"] for g in s2["class_attractiveness"]["swing"]} == {"Stocks", "Forex", "Commodities", "Indices", "Crypto"}
    gc = next(i for i in s2["instruments"] if i["id"] == "GC")
    assert gc["futures"]["root"] == "GC" and gc["futures"]["front"]["code"].startswith("GC")
    for prof, o in s2["opportunities"].items():
        assert o["count"] > 0 or o["message"] == "NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED"
        for item in o["items"]:
            sc = {x["scenario"]: x for x in item["plan"]["scenarios"]}
            assert sc["Conservative"]["pnl"] < 0 < sc["Optimistic"]["pnl"] and all(x["label"] == "hypothetical" for x in sc.values())
            assert item["plan"]["invalidation"] and item["plan"]["estimated_costs"] > 0
    assert s2["summaries"]["daily"]["top_gainers"] and isinstance(s2["avoid"], list)
    bars = json.loads((tmp_path / "bars" / "D1" / "AAA.json").read_text())
    assert len(bars["bars"]) == 700 and len(bars["bars"][0]) == 6


def test_no_opportunity_message_when_nothing_qualifies(tmp_path):
    flat = {"F": synth(700, 0.0, 0.002, seed=11)}
    snap = run_scan(tmp_path, [Asset("F", "Flat", "stock", "F")], ProviderChain([FakeProvider("yahoo", flat)]), intraday=False,
                    with_history=False, today=date(2026, 12, 5))
    assert any(o["message"] == "NO ATTRACTIVE OPPORTUNITY CURRENTLY DETECTED" for o in snap["opportunities"].values())


@pytest.mark.skipif(not (ROOT / "data/raw/yahoo_daily").exists(), reason="user data absent")
def test_offline_scan_on_user_fx_files(tmp_path):
    from qmulti.universe import load_universe

    snap = run_scan(tmp_path, load_universe(classes={"forex"}), intraday=False, offline=True, local_csv=ROOT / "data/raw/yahoo_daily",
                    today=date(2026, 12, 5))
    assert snap["counts"]["with_data"] == 7
    eu = next(i for i in snap["instruments"] if i["id"] == "EURUSD")
    assert eu["data_status"]["provider"] == "local_csv" and eu["data_status"]["stale"] is True  # honest staleness
    assert not eu["data_status"].get("rebuilt_snapshot_close")  # files already rebuilt by the provider (no double rebuild)
