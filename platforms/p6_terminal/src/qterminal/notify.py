"""Intelligent notification system (module A).

Telegram requires QF_TELEGRAM_BOT_TOKEN and QF_TELEGRAM_CHAT_ID (create a bot with
@BotFather, send it a message, read your chat id from getUpdates). Without them, alerts go
to the console/log notifier. Messages are de-duplicated and rate-limited so a flapping
condition cannot spam the phone.

Alert triggers wired by AlertRouter:
  - STRONG/MODERATE BUY or SELL signal               (topic: signals)
  - abnormal spread                                   (risk.alerts ABNORMAL_SPREAD)
  - major economic event approaching                  (calendar.upcoming)
  - daily loss limit / any risk-limit breach          (risk.alerts LIMIT_BREACH)
  - robot stopped / broker connection lost            (system.health, risk.alerts)
  - reconciliation mismatch                           (risk.alerts RECONCILIATION_MISMATCH)
"""
from __future__ import annotations

import hashlib
import logging
import time
from collections import deque
from typing import Protocol

from qcore.bus import EventBus

log = logging.getLogger(__name__)


class Notifier(Protocol):
    async def send(self, text: str, severity: str = "INFO") -> bool: ...


class ConsoleNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, text: str, severity: str = "INFO") -> bool:
        self.sent.append((severity, text))
        log.log(logging.WARNING if severity in ("WARNING", "CRITICAL") else logging.INFO, "[ALERT %s] %s", severity, text)
        return True


class TelegramNotifier:
    API = "https://api.telegram.org"

    def __init__(self, token: str, chat_id: str, transport=None, timeout: float = 10.0) -> None:
        if not token or not chat_id:
            raise ValueError("Telegram requires QF_TELEGRAM_BOT_TOKEN and QF_TELEGRAM_CHAT_ID")
        self._token, self.chat_id = token, chat_id
        self._transport, self.timeout = transport, timeout
        self.errors = 0

    async def send(self, text: str, severity: str = "INFO") -> bool:
        import httpx

        icon = {"CRITICAL": "🛑", "WARNING": "⚠️", "SIGNAL": "📈", "INFO": "ℹ️"}.get(severity, "")
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self._transport) as c:
                r = await c.post(f"{self.API}/bot{self._token}/sendMessage",
                                 json={"chat_id": self.chat_id, "text": f"{icon} {text}"[:4000], "disable_web_page_preview": True})
                ok = r.status_code == 200 and r.json().get("ok", False)
                if not ok:
                    self.errors += 1
                    log.error("telegram send failed: HTTP %s", r.status_code)
                return ok
        except Exception as exc:  # never let alerting crash trading
            self.errors += 1
            log.error("telegram error: %s", type(exc).__name__)
            return False


class RateLimitedNotifier:
    """Dedup identical messages within `dedup_s` and cap at `max_per_min` (CRITICAL bypasses the cap)."""

    def __init__(self, inner: Notifier, dedup_s: float = 300.0, max_per_min: int = 12) -> None:
        self.inner, self.dedup_s, self.max_per_min = inner, dedup_s, max_per_min
        self._seen: dict[str, float] = {}
        self._times: deque[float] = deque()
        self.suppressed = 0

    async def send(self, text: str, severity: str = "INFO") -> bool:
        now = time.monotonic()
        key = hashlib.sha1(text.encode()).hexdigest()
        if now - self._seen.get(key, -1e9) < self.dedup_s:
            self.suppressed += 1
            return False
        while self._times and now - self._times[0] > 60:
            self._times.popleft()
        if severity != "CRITICAL" and len(self._times) >= self.max_per_min:
            self.suppressed += 1
            return False
        self._seen[key] = now
        self._times.append(now)
        return await self.inner.send(text, severity)


def fmt_signal(s: dict) -> str:
    return (f"{s['grade']} {s['direction']} {s['symbol']} [{s['strategy_id']}]\n"
            f"entry {s.get('entry')}  SL {s.get('stop_loss')}  TP {s.get('take_profit')}  R:R {s.get('risk_reward')}\n"
            f"score {s.get('confidence_score')} (heuristic)  regime {s.get('regime')}  spread {s.get('spread_pips')} pips\n"
            f"valid until {s.get('expires_at')}")


class AlertRouter:
    def __init__(self, bus: EventBus, notifier: Notifier, signal_grades: tuple[str, ...] = ("STRONG", "MODERATE")) -> None:
        self.notifier = notifier
        self.signal_grades = signal_grades
        self.count = 0
        bus.subscribe("signals", self._on_signal)
        bus.subscribe("risk.alerts", self._on_risk)
        bus.subscribe("risk.state", self._on_state)
        bus.subscribe("system.health", self._on_health)
        bus.subscribe("calendar.upcoming", self._on_event)

    async def _send(self, text: str, sev: str) -> None:
        if await self.notifier.send(text, sev):
            self.count += 1

    async def _on_signal(self, _t: str, s: dict) -> None:
        if s.get("direction") in ("BUY", "SELL") and s.get("grade") in self.signal_grades:
            await self._send(fmt_signal(s), "SIGNAL")

    async def _on_risk(self, _t: str, m: dict) -> None:
        typ = m.get("type")
        if typ == "ABNORMAL_SPREAD":
            await self._send(f"Abnormal spread on {m['symbol']}: {m['spread_pips']:.1f} pips (median {m['median_pips']:.1f})", "WARNING")
        elif typ == "LIMIT_BREACH":
            name = m.get("limit")
            label = {"daily_loss": "DAILY LOSS LIMIT REACHED", "broker_connection": "BROKER CONNECTION LOST",
                     "max_drawdown": "MAX DRAWDOWN BREACHED", "emergency_stop": "EMERGENCY STOP"}.get(name, f"Risk limit breached: {name}")
            await self._send(f"{label} - state {m.get('state')} (value {m.get('value')}, limit {m.get('limit_value')})", m.get("severity", "WARNING"))
        elif typ == "RECONCILIATION_MISMATCH":
            await self._send(f"Position reconciliation mismatch: {m.get('differences')}", "CRITICAL")

    async def _on_state(self, _t: str, m: dict) -> None:
        if m.get("state") == "HALTED":
            await self._send(f"Trading HALTED: {m.get('reason')}", "CRITICAL")

    async def _on_health(self, _t: str, m: dict) -> None:
        if m.get("status") in ("DISCONNECTED", "EMERGENCY_SHUTDOWN", "STOPPED", "DOWN"):
            await self._send(f"{m.get('component', 'system')} {m.get('status')}: {m.get('error') or m.get('reason') or ''}", "CRITICAL")

    async def _on_event(self, _t: str, e: dict) -> None:
        await self._send(f"High-impact event in {e.get('minutes_until')} min: {e.get('currency')} {e.get('title')}", "WARNING")
