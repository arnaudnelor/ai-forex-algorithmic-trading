"""Worker post-steps: event risk, plan follow-up, portfolio risk limits, alert de-duplication, Telegram gating."""
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from qmulti.events import EVENT_FACTOR, apply_event_risk, currencies, upcoming_for
from qmulti.post import evaluate, portfolio_risk, send_telegram, write_alerts

NOW = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
EV = [{"date": "2026-12-08T13:30:00+00:00", "currency": "USD", "title": "CPI m/m", "impact": "high"},
      {"date": "2026-12-20T13:30:00+00:00", "currency": "USD", "title": "GDP", "impact": "high"}]


def A(i, cls, ccy=None):
    return SimpleNamespace(id=i, asset_class=cls, currency=ccy)


def test_currencies_by_asset_class():
    assert set(currencies(A("EURUSD", "forex"))) == {"EUR", "USD"}
    assert currencies(A("IDX_GSPTSE", "index")) == ("CAD",)
    assert currencies(A("RY_TO", "stock", "CAD")) == ("CAD",)
    assert set(currencies(A("6J", "futures"))) == {"JPY", "USD"}


def test_event_window_depends_on_profile_and_never_changes_direction():
    assert len(upcoming_for(A("EURUSD", "forex"), EV, NOW, 72)) == 1          # CPI in 25.5h, GDP outside
    rk = {p: {"score": 80.0, "direction": 1, "why_low": []} for p in ("scalping", "day", "swing", "position")}
    ev = apply_event_risk(A("EURUSD", "forex"), rk, EV, NOW)
    assert ev and ev[0]["title"] == "CPI m/m"
    assert rk["swing"]["score"] == round(80 * EVENT_FACTOR, 2) and "CPI" in rk["swing"]["why_low"][0]
    assert rk["day"]["score"] == 80.0 and rk["position"]["score"] == 80.0  # 25.5h > 24h window; position ignores events
    assert all(r["direction"] == 1 for r in rk.values())
    rk2 = {"swing": {"score": 80.0, "direction": 1, "why_low": []}}
    assert apply_event_risk(A("USDJPY_X", "crypto"), rk2, EV, NOW) == [] and rk2["swing"]["score"] == 80.0


def _bars(rows):
    idx = pd.date_range("2026-11-02", periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def test_plan_follow_up_target_stop_same_bar_and_expiry():
    plan = {"direction": "Bullish", "entry": 100.0, "stop": 98.0, "target": 104.0}
    det = pd.Timestamp("2026-11-02", tz="UTC")
    b = _bars([[100, 100, 100, 100], [100, 101, 99, 100.5], [100.5, 104.5, 100, 104]])
    assert evaluate(plan, det, b, 15, 0.05) == {"outcome": "target", "exit_date": "2026-11-04", "bars_held": 2, "r": 1.95}
    both = _bars([[100, 100, 100, 100], [100, 105, 97, 100]])
    assert evaluate(plan, det, both, 15, 0)["outcome"] == "stop"            # conservative
    flat = _bars([[100, 100, 100, 100]] + [[100, 101, 99.5, 101]] * 3)
    r = evaluate(plan, det, flat, 2, 0)
    assert r["outcome"] == "expired" and r["r"] == 0.5
    short = {"direction": "Bearish", "entry": 100.0, "stop": 102.0, "target": 96.0}
    assert evaluate(short, det, _bars([[100] * 4, [100, 101, 95, 96]]), 15, 0)["outcome"] == "target"
    assert evaluate(plan, det, _bars([[100] * 4, [100, 101, 99, 100.6]]), 15, 0)["outcome"] == "open"


def test_portfolio_risk_and_limits(tmp_path):
    (tmp_path / "bars" / "D1").mkdir(parents=True)
    rng = np.random.default_rng(1)
    t0 = int(pd.Timestamp("2025-01-01", tz="UTC").timestamp())
    items = []
    for k, (iid, grp) in enumerate([("AAA", "Stocks"), ("BBB", "Stocks"), ("EURUSD", "Forex")]):
        px = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300)))
        (tmp_path / "bars" / "D1" / f"{iid}.json").write_text(json.dumps({"bars": [[t0 + 86400 * i, p, p, p, p, None] for i, p in enumerate(px)]}))
        items.append({"id": iid, "group": grp, "plan": {"direction": "Bullish" if k else "Bearish", "position_notional": 120000 if grp == "Stocks" else 400000, "risk_amount": 1000}})
    (tmp_path / "latest.json").write_text(json.dumps({"opportunities": {"swing": {"items": items}}}))
    lim = tmp_path / "lim.json"
    lim.write_text(json.dumps({"max_portfolio_var99_pct": 0.5, "max_class_exposure_pct": {"Forex": 600, "default": 150}}))
    r = portfolio_risk(tmp_path, lim)
    assert r["var"]["cvar_99"] >= r["var"]["hist_99"] > r["var"]["hist_95"] > 0
    assert r["exposure_by_class_pct"] == {"Stocks": 240.0, "Forex": 400.0}
    assert any("VaR99" in b for b in r["breaches"]) and any("Stocks exposure" in b for b in r["breaches"])
    assert not any("Forex exposure" in b for b in r["breaches"])
    assert set(r["stress"]) >= {"Equities -10%", "worst historical 5-day (sample)"}


def test_alert_dedup_and_telegram_gating(tmp_path, monkeypatch):
    al = [{"key": "k1", "at": datetime.now(timezone.utc).isoformat(timespec="minutes"), "kind": "event", "severity": "warning", "title": "USD CPI in 5h", "detail": "", "instruments": []}]
    assert len(write_alerts(tmp_path, al)) == 1
    assert write_alerts(tmp_path, al) == []                                # same alert within 24h is not repeated
    monkeypatch.delenv("QF_TELEGRAM_BOT_TOKEN", raising=False)
    assert send_telegram(al)["sent"] == 0
    monkeypatch.setenv("QF_TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("QF_TELEGRAM_CHAT_ID", "c")
    calls = []

    class T:
        def post(self, url, json):
            calls.append((url, json))
            return SimpleNamespace(status_code=200)

    assert send_telegram(al, "warning", T())["sent"] == 1 and "CPI" in calls[0][1]["text"]
    assert send_telegram([{**al[0], "severity": "info"}], "warning", T())["reason"] == "nothing above threshold"


def test_hourly_aggregation_fallback_only_for_24h_markets():
    from qmulti.providers import YahooHourlyAggProvider

    t0 = int(pd.Timestamp("2026-12-01", tz="UTC").timestamp())
    ts = [t0 + 3600 * k for k in range(48)]
    closes = [7.0 + 0.001 * k for k in range(48)]
    payload = {"chart": {"result": [{"meta": {"currency": "CNH"}, "timestamp": ts,
                                     "indicators": {"quote": [{"open": closes, "high": [c + 0.002 for c in closes], "low": [c - 0.002 for c in closes], "close": closes, "volume": [0] * 48}]}}]}}

    class C:
        def get(self, url, params=None):
            assert params["interval"] == "60m"
            return SimpleNamespace(status_code=200, json=lambda: payload, raise_for_status=lambda: None)

    p = YahooHourlyAggProvider(client=C())
    b = p.daily(SimpleNamespace(id="USDCNH", asset_class="forex", yahoo="CNH=X"))
    assert len(b.df) == 2 and b.df["open"].iloc[0] == 7.0 and b.df["close"].iloc[0] == closes[23]
    assert b.df["high"].iloc[1] == max(closes[24:]) + 0.002
    assert "aggregated" in b.delayed
    assert p.daily(SimpleNamespace(id="AAPL", asset_class="stock", yahoo="AAPL")) is None
