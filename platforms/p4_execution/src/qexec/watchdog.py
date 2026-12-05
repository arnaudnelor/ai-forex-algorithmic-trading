"""Connection watchdog: detects broker disconnection and stale market data, blocks entries via
the risk engine, reconnects with exponential backoff and reconciles after recovery."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from qrisk.engine import RiskEngine, RiskState

from .brokers.base import Broker
from .oms import OrderManager

log = logging.getLogger(__name__)


class ConnectionWatchdog:
    def __init__(self, broker: Broker, oms: OrderManager, risk: RiskEngine, max_quote_age_s: float = 30.0,
                 base_backoff_s: float = 1.0, max_backoff_s: float = 60.0) -> None:
        self.broker, self.oms, self.risk = broker, oms, risk
        self.max_quote_age_s = max_quote_age_s
        self.base, self.cap = base_backoff_s, max_backoff_s
        self.last_quote: datetime | None = None
        self.status = "UNKNOWN"
        self.reconnects = 0
        self.events: list[dict] = []

    def quote_seen(self, ts: datetime) -> None:
        self.last_quote = ts

    async def check_once(self, now: datetime | None = None) -> str:
        now = now or datetime.now(timezone.utc)
        if not self.broker.is_connected():
            await self._handle_disconnect()
            return self.status
        if self.last_quote and (now - self.last_quote).total_seconds() > self.max_quote_age_s:
            self.status = "STALE_DATA"
            await self.risk.breach("stale_market_data", (now - self.last_quote).total_seconds(), self.max_quote_age_s,
                                   RiskState.ENTRIES_BLOCKED, "WARNING")
            return self.status
        self.status = "OK"
        return self.status

    async def _handle_disconnect(self) -> None:
        self.status = "DISCONNECTED"
        self.events.append({"ts": str(datetime.now(timezone.utc)), "event": "disconnected"})
        await self.risk.breach("broker_connection", None, None, RiskState.ENTRIES_BLOCKED, "CRITICAL", {"reason": "broker connection lost"})
        delay = self.base
        for attempt in range(1, 8):
            try:
                await self.broker.connect()
                if self.broker.is_connected():
                    self.reconnects += 1
                    rec = await self.oms.reconcile("post_reconnect")
                    self.events.append({"ts": str(datetime.now(timezone.utc)), "event": "reconnected", "attempt": attempt, "reconciled": rec["ok"]})
                    if rec["ok"] and self.risk.state_reason.startswith("broker_connection"):
                        await self.risk.reset("watchdog", "broker reconnected and positions reconciled")
                    self.status = "RECOVERED" if rec["ok"] else "RECOVERED_MISMATCH"
                    return
            except Exception as exc:
                log.warning("reconnect attempt %d failed: %s", attempt, exc)
            await asyncio.sleep(delay)
            delay = min(self.cap, delay * 2)
        self.status = "DOWN"

    async def run(self, interval_s: float = 5.0) -> None:  # pragma: no cover - long-running loop
        while True:
            await self.check_once()
            await asyncio.sleep(interval_s)
