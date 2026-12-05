"""Integration tests against REAL infrastructure (skipped when not configured).

  QF_TEST_PG_URL=postgresql+psycopg://postgres@/quantforge_test?host=/tmp&port=5433
  QF_TEST_REDIS_URL=redis://127.0.0.1:6380/0

CI provides both through service containers (see .github/workflows/ci.yml).
"""
import asyncio
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from qcore.audit import AuditTrail
from qcore.db import Repository, init_db, make_engine
from qcore.models import ClosedTrade, Side

PG = os.environ.get("QF_TEST_PG_URL")
REDIS = os.environ.get("QF_TEST_REDIS_URL")


@pytest.fixture(scope="module")
def pg_repo():
    if not PG:
        pytest.skip("QF_TEST_PG_URL not set")
    eng = make_engine(PG)
    from qcore.db.schema import Base

    Base.metadata.drop_all(eng)
    info = init_db(eng)
    repo = Repository(eng)
    repo.info = info
    return repo


def test_postgres_schema_upsert_and_roundtrip(pg_repo):
    assert pg_repo.health()["ok"] and pg_repo.dialect == "postgresql"
    idx = pd.date_range("2024-01-01", periods=1000, freq="1min", tz="UTC")
    df = pd.DataFrame({"open": 1.1, "high": 1.1002, "low": 1.0998, "close": np.linspace(1.1, 1.2, 1000), "spread": 0.00008}, index=idx)
    assert pg_repo.upsert_bars("EURUSD", "M1", df, "test") == 1000
    df2 = df.copy()
    df2["close"] = 2.0
    pg_repo.upsert_bars("EURUSD", "M1", df2.iloc[:10], "test")  # ON CONFLICT DO UPDATE
    out = pg_repo.load_bars("EURUSD", "M1")
    assert len(out) == 1000 and (out["close"].iloc[:10] == 2.0).all() and out["close"].iloc[-1] == pytest.approx(1.2)
    assert out.index.tz is not None


def test_postgres_audit_chain_and_trades(pg_repo):
    at = AuditTrail(pg_repo)
    for i in range(20):
        at.record("evt", {"i": i, "x": [1, 2.5, None]}, correlation_id="c")
    ok, n, _ = at.verify_chain()
    assert ok and n >= 20
    now = datetime.now(timezone.utc)
    pg_repo.save_trade(ClosedTrade(symbol="EURUSD", strategy_id="s", side=Side.BUY, units=1000, entry_price=1.1, exit_price=1.2, opened_at=now,
                                   closed_at=now, exit_reason="tp", gross_pnl=100, costs=1, net_pnl=99))
    assert pg_repo.trades()[0].net_pnl == 99


def test_postgres_full_ingestion_from_user_files(pg_repo):
    from pathlib import Path

    from qmarket.service import MarketIntelService

    folder = Path(__file__).resolve().parents[2] / "data" / "raw" / "yahoo_daily"
    if not folder.exists():
        pytest.skip("user data absent")
    reps = MarketIntelService(pg_repo).ingest_yahoo_folder(folder)
    assert all(r.passed for r in reps)
    assert {r["symbol"] for r in pg_repo.bar_inventory() if r["timeframe"] == "D1"} >= {"EURUSD", "USDJPY"}


def test_redis_bus_roundtrip():
    if not REDIS:
        pytest.skip("QF_TEST_REDIS_URL not set")
    from qcore.bus import RedisBus

    async def go():
        bus = RedisBus(REDIS)
        assert await bus.ping()
        got = []
        bus.subscribe("signals", lambda t, m: got.append((t, m)))
        bus.subscribe("quotes.*", lambda t, m: got.append((t, m)))
        await bus.start()
        await asyncio.sleep(0.2)
        pub = RedisBus(REDIS)  # a different process would publish like this
        await pub.publish("signals", {"symbol": "EURUSD", "direction": "BUY"})
        await pub.publish("quotes.USDJPY", {"bid": 150.0})
        await pub.publish("other", {"x": 1})
        for _ in range(50):
            if len(got) >= 2:
                break
            await asyncio.sleep(0.05)
        await bus.close()
        await pub.close()
        return got

    got = asyncio.run(go())
    assert ("signals", {"symbol": "EURUSD", "direction": "BUY"}) in got and any(t == "quotes.USDJPY" for t, _ in got)
    assert all(t != "other" for t, _ in got)
