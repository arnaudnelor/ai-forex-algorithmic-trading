"""Streaming runtime: completed bars in -> ranked signals out (persisted, published, audited)."""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

import pandas as pd

from qcore.audit import AuditTrail
from qcore.bus import EventBus
from qcore.db import Repository
from qcore.models import Signal

from .service import SignalService

log = logging.getLogger(__name__)


class SignalRuntime:
    def __init__(self, service: SignalService, repo: Repository | None = None, bus: EventBus | None = None,
                 audit: AuditTrail | None = None, window: int = 600,
                 events_provider: Callable[[], list[dict]] | None = None, risk_blocked: Callable[[], bool] | None = None) -> None:
        self.svc = service
        self.repo, self.bus, self.audit = repo, bus, audit
        self.window = window
        self.events_provider = events_provider
        self.risk_blocked = risk_blocked
        self.bars: dict[str, pd.DataFrame] = {}
        self.latest: dict[str, Signal] = {}
        self.history: list[Signal] = []

    def seed(self, symbol: str, df: pd.DataFrame) -> None:
        self.bars[symbol] = df.iloc[-self.window :].copy()

    async def on_bar(self, symbol: str, bar: dict, now: datetime | None = None) -> Signal:
        ts = pd.Timestamp(bar["ts"])
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
        row = pd.DataFrame([{k: bar[k] for k in ("open", "high", "low", "close") if k in bar} | ({"spread": bar["spread"]} if bar.get("spread") is not None else {})],
                           index=pd.DatetimeIndex([ts]))
        df = pd.concat([self.bars.get(symbol, pd.DataFrame()), row])
        df = df[~df.index.duplicated(keep="last")].iloc[-self.window :]
        self.bars[symbol] = df
        F = self.svc.features(df)
        sig = self.svc.generate_at(symbol, F, len(F) - 1, now=now, events=self.events_provider() if self.events_provider else None,
                                   risk_blocked=self.risk_blocked() if self.risk_blocked else False)
        self.latest[symbol] = sig
        self.history.append(sig)
        if self.repo:
            self.repo.save_signal(sig)
        if self.audit:
            self.audit.record("signal_generated", {"signal": sig.model_dump(mode="json"),
                                                   "market_at_decision": {"bar": {k: (str(v) if k == "ts" else v) for k, v in bar.items()},
                                                                          "atr": float(F["atr"].iat[-1]) if F["atr"].iat[-1] == F["atr"].iat[-1] else None,
                                                                          "regime": F["regime"].iat[-1]}},
                              entity_id=sig.signal_id, correlation_id=sig.signal_id)
        if self.bus:
            await self.bus.publish("signals", sig.model_dump(mode="json"))
        return sig

    def ranked(self) -> list[Signal]:
        return self.svc.rank(list(self.latest.values()))
