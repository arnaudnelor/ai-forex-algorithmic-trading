"""Platform 6 tests: notifications, reporting exports, API contract (in-process ASGI)."""
import asyncio
import json
import warnings
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from qcore.bus import InMemoryBus
from qcore.config import Settings
from qterminal.notify import AlertRouter, ConsoleNotifier, RateLimitedNotifier, TelegramNotifier

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[3]
REAL = ROOT / "data" / "raw" / "yahoo_daily"


def test_telegram_request_format_with_mock_transport():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"ok": True, "result": {}})

    tg = TelegramNotifier("123:ABC", "42", transport=httpx.MockTransport(handler))
    assert asyncio.run(tg.send("hello", "CRITICAL"))
    assert seen["url"].endswith("/bot123:ABC/sendMessage") and seen["body"]["chat_id"] == "42" and "hello" in seen["body"]["text"]
    bad = TelegramNotifier("1:x", "1", transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"ok": False})))
    assert not asyncio.run(bad.send("x")) and bad.errors == 1


def test_rate_limit_and_dedup():
    inner = ConsoleNotifier()
    n = RateLimitedNotifier(inner, dedup_s=60, max_per_min=3)

    async def go():
        for i in range(10):
            await n.send(f"m{i}")
        await n.send("m0")
        await n.send("critical!", "CRITICAL")

    asyncio.run(go())
    assert [t for _, t in inner.sent] == ["m0", "m1", "m2", "critical!"] and n.suppressed == 8


def test_alert_router_triggers():
    bus = InMemoryBus()
    out = ConsoleNotifier()
    AlertRouter(bus, out)

    async def go():
        await bus.publish("signals", {"direction": "BUY", "grade": "STRONG", "symbol": "EURUSD", "strategy_id": "e", "entry": 1.1})
        await bus.publish("signals", {"direction": "BUY", "grade": "WEAK", "symbol": "EURUSD", "strategy_id": "e"})
        await bus.publish("signals", {"direction": "WAIT", "grade": "NO_TRADE", "symbol": "EURUSD", "strategy_id": "x"})
        await bus.publish("risk.alerts", {"type": "LIMIT_BREACH", "limit": "daily_loss", "state": "ENTRIES_BLOCKED", "value": -2.1, "limit_value": -2, "severity": "CRITICAL"})
        await bus.publish("risk.alerts", {"type": "ABNORMAL_SPREAD", "symbol": "GBPJPY", "spread_pips": 9.0, "median_pips": 2.5})
        await bus.publish("system.health", {"component": "data_feed", "status": "DISCONNECTED", "error": "timeout"})
        await bus.publish("risk.alerts", {"type": "LIMIT_BREACH", "limit": "broker_connection", "state": "ENTRIES_BLOCKED", "value": None, "limit_value": None})
        await bus.publish("calendar.upcoming", {"minutes_until": 15, "currency": "USD", "title": "CPI"})

    asyncio.run(go())
    texts = [t for _, t in out.sent]
    assert len(texts) == 6
    assert "STRONG BUY EURUSD" in texts[0] and "DAILY LOSS LIMIT" in texts[1] and "Abnormal spread" in texts[2]
    assert "DISCONNECTED" in texts[3] and "BROKER CONNECTION LOST" in texts[4] and "CPI" in texts[5]


@pytest.fixture(scope="module")
def eco(tmp_path_factory):
    if not REAL.exists():
        pytest.skip("user data not present")
    from qterminal.ecosystem import Ecosystem

    d = tmp_path_factory.mktemp("eco")
    st = Settings(database_url=f"sqlite:///{d/'t.db'}", data_dir=d, config_dir=d)
    e = Ecosystem(st)
    e.reports.out = d / "reports"
    e.bootstrap(REAL)
    e.calibrate_signals()
    res = asyncio.run(e.replay(0.92))
    e._replay = res
    return e


def test_replay_and_reports(eco):
    r = eco._replay
    assert r.bars > 50 and r.signals == r.bars * 7 and r.audit_ok
    for kind, files in r.report_files.items():
        for fmt_, p in files.items():
            assert Path(p).exists() and Path(p).stat().st_size > 100, (kind, fmt_)
    from openpyxl import load_workbook

    wb = load_workbook(r.report_files["daily_trading"]["xlsx"])
    assert "Summary" in wb.sheetnames
    assert Path(r.report_files["daily_risk"]["pdf"]).read_bytes()[:4] == b"%PDF"


def test_api_contract(eco):
    from qterminal.api import create_app

    app = create_app(eco)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            out = {}
            for ep in ("health", "market", "signals", "execution", "performance", "risk", "lab", "system", "reports"):
                rr = await c.get(f"/api/{ep}")
                out[ep] = (rr.status_code, rr.json())
            out["bars"] = (await c.get("/api/market/bars/EURUSD?limit=5")).json()
            t1 = await c.get("/api/reports/..%2F..%2Fsecret")
            out["traversal"] = t1.status_code
            out["traversal_body"] = t1.text[:200]
            out["stop"] = (await c.post("/api/risk/emergency-stop", json={"reason": "test"})).json()
            out["state_after"] = (await c.get("/api/health")).json()["risk_state"]
            out["reset"] = (await c.post("/api/risk/reset", json={"operator": "tester", "reason": "test"})).json()
            return out

    o = asyncio.run(go())
    assert all(o[k][0] == 200 for k in ("health", "market", "signals", "execution", "performance", "risk", "lab", "system", "reports"))
    assert len(o["bars"]) == 5 and o["traversal"] == 404
    assert o["market"][1]["pairs"] and o["system"][1]["components"]["audit_trail"]["status"] == "OK"
    assert o["system"][1]["components"]["live_trading"]["enabled"] is False
    assert o["state_after"] == "HALTED" and o["reset"]["state"] == "NORMAL"
    body = json.dumps(o["system"][1])
    assert "dev-only-change-me" not in body  # secrets never exposed


def test_api_token_enforced(eco):
    from pydantic import SecretStr

    from qterminal.api import create_app

    eco.settings.api_token = SecretStr("s3cret-token")
    try:
        app = create_app(eco)

        async def go():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                a = (await c.get("/api/risk")).status_code
                b = (await c.get("/api/risk", headers={"Authorization": "Bearer s3cret-token"})).status_code
                return a, b

        assert asyncio.run(go()) == (401, 200)
    finally:
        eco.settings.api_token = None
