"""Real-time engine: feed -> spread monitor -> bar aggregator -> storage + event bus.

Feeds implement `async stream() -> AsyncIterator[Quote]`:
  ReplayFeed (tested, replays stored bars/ticks), OandaMarketData.stream, IBKRMarketData.stream
"""
from __future__ import annotations

import asyncio
import logging
import statistics
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from qcore.bus import EventBus
from qcore.db import Repository
from qcore.instruments import REGISTRY
from qcore.models import Quote, utcnow
from qcore.timeutil import TF_MINUTES

log = logging.getLogger(__name__)


class ReplayFeed:
    """Replays historical bars as quotes (4 per bar: O, H/L in path order, C) or ticks.

    Bars without measured spread get the instrument's ASSUMED spread (flagged source).
    `speed=0` replays as fast as possible.
    """

    def __init__(self, data: dict[str, pd.DataFrame], speed: float = 0.0, path: bool = False) -> None:
        self.data = data
        self.speed = speed
        self.path = path

    async def stream(self) -> AsyncIterator[Quote]:
        events = []
        for sym, df in self.data.items():
            inst = REGISTRY.get(sym)
            is_ticks = "bid" in df.columns
            for ts, row in zip(df.index, df.itertuples(index=False)):
                if is_ticks:
                    events.append((ts, sym, row.bid, row.ask, "replay_ticks"))
                    continue
                spr = getattr(row, "spread", None)
                assumed = spr is None or pd.isna(spr)
                s = inst.from_pips(inst.assumed_spread_pips) if assumed else spr
                if not self.path:
                    pts = [row.close]
                elif row.close >= row.open:  # bullish bar: assume O -> L -> H -> C
                    pts = [row.open, row.low, row.high, row.close]
                else:  # bearish bar: O -> H -> L -> C
                    pts = [row.open, row.high, row.low, row.close]
                dur = pd.Timedelta(minutes=TF_MINUTES.get(_tf_of(df), 1))
                step = dur / len(pts)
                for k, p in enumerate(pts):
                    t = ts + step * (k + 1) - pd.Timedelta(microseconds=1)  # all quotes inside the bar
                    events.append((t, sym, p - s / 2, p + s / 2, "replay_assumed_spread" if assumed else "replay"))
        events.sort(key=lambda e: e[0])
        prev = None
        for ts, sym, bid, ask, src in events:
            if self.speed and prev is not None:
                await asyncio.sleep(max(0.0, (ts - prev).total_seconds() / self.speed))
            prev = ts
            yield Quote(symbol=sym, ts=ts.to_pydatetime(), bid=float(bid), ask=float(ask), source=src)


def _tf_of(df: pd.DataFrame) -> str:
    from qcore.timeutil import infer_timeframe

    return df.attrs.get("timeframe") or infer_timeframe(df.index)


@dataclass
class SpreadStats:
    symbol: str
    current_pips: float
    median_pips: float
    p95_pips: float
    abnormal: bool
    samples: int


class SpreadMonitor:
    """Rolling spread statistics; abnormal = current > max(abs_limit, k x rolling median)."""

    def __init__(self, window: int = 2000, k: float = 2.5, abs_limit_pips: dict[str, float] | None = None) -> None:
        self.window, self.k = window, k
        self.abs_limit = abs_limit_pips or {}
        self._buf: dict[str, deque[float]] = {}
        self.latest: dict[str, SpreadStats] = {}

    def update(self, q: Quote) -> SpreadStats:
        inst = REGISTRY.get(q.symbol)
        pips = inst.to_pips(q.ask - q.bid)
        buf = self._buf.setdefault(q.symbol, deque(maxlen=self.window))
        buf.append(pips)
        med = statistics.median(buf)
        p95 = sorted(buf)[int(0.95 * (len(buf) - 1))]
        thresh = max(self.abs_limit.get(q.symbol, 0.0), self.k * med)
        st = SpreadStats(q.symbol, pips, med, p95, len(buf) >= 20 and pips > thresh, len(buf))
        self.latest[q.symbol] = st
        return st


@dataclass
class _Bar:
    start: datetime
    open: float
    high: float
    low: float
    close: float
    spr_sum: float = 0.0
    spr_max: float = 0.0
    n: int = 0


class BarAggregator:
    """Quotes -> completed OHLC(mid) bars with mean/max spread and tick count."""

    def __init__(self, timeframe: str = "M1") -> None:
        self.timeframe = timeframe
        self.step = timedelta(minutes=TF_MINUTES[timeframe])
        self._cur: dict[str, _Bar] = {}

    def _floor(self, ts: datetime) -> datetime:
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        n = (ts - epoch) // self.step
        return epoch + n * self.step

    def update(self, q: Quote) -> dict | None:
        ts = q.ts if q.ts.tzinfo else q.ts.replace(tzinfo=timezone.utc)
        start = self._floor(ts)
        mid, spr = q.mid, q.spread
        cur = self._cur.get(q.symbol)
        done = None
        if cur is not None and start > cur.start:
            done = self._emit(q.symbol, cur)
            cur = None
        if cur is None:
            cur = _Bar(start, mid, mid, mid, mid)
            self._cur[q.symbol] = cur
        cur.high, cur.low, cur.close = max(cur.high, mid), min(cur.low, mid), mid
        cur.spr_sum += spr
        cur.spr_max = max(cur.spr_max, spr)
        cur.n += 1
        return done

    def _emit(self, sym: str, b: _Bar) -> dict:
        return dict(symbol=sym, timeframe=self.timeframe, ts=b.start, open=b.open, high=b.high, low=b.low, close=b.close,
                    spread=b.spr_sum / b.n, spread_max=b.spr_max, volume=float(b.n))

    def flush(self) -> list[dict]:
        out = [self._emit(s, b) for s, b in self._cur.items()]
        self._cur.clear()
        return out


@dataclass
class FeedHealth:
    connected: bool = False
    quotes: int = 0
    bars: int = 0
    last_quote: dict[str, datetime] = field(default_factory=dict)
    errors: int = 0
    reconnects: int = 0
    started_at: datetime | None = None

    def stale_symbols(self, now: datetime, max_age_s: float = 30.0) -> list[str]:
        return [s for s, t in self.last_quote.items() if (now - t).total_seconds() > max_age_s]


class RealtimeEngine:
    def __init__(self, feed_factory: Callable[[], AsyncIterator[Quote]], repo: Repository | None, bus: EventBus | None,
                 timeframe: str = "M1", spread_monitor: SpreadMonitor | None = None, source: str = "live",
                 max_reconnects: int = 10) -> None:
        self.feed_factory = feed_factory
        self.repo, self.bus = repo, bus
        self.agg = BarAggregator(timeframe)
        self.spreads = spread_monitor or SpreadMonitor()
        self.source = source
        self.health = FeedHealth()
        self.max_reconnects = max_reconnects
        self.latest: dict[str, Quote] = {}
        self._pending: list[dict] = []

    async def _handle(self, q: Quote) -> None:
        self.health.quotes += 1
        self.health.last_quote[q.symbol] = q.ts
        self.latest[q.symbol] = q
        st = self.spreads.update(q)
        if self.bus:
            await self.bus.publish(f"quotes.{q.symbol}", q.model_dump(mode="json") | {"spread_pips": st.current_pips, "spread_abnormal": st.abnormal})
            if st.abnormal:
                await self.bus.publish("risk.alerts", {"type": "ABNORMAL_SPREAD", "symbol": q.symbol, "spread_pips": st.current_pips, "median_pips": st.median_pips})
        bar = self.agg.update(q)
        if bar:
            await self._bar(bar)

    async def _bar(self, bar: dict) -> None:
        self.health.bars += 1
        self._pending.append(bar)
        if self.bus:
            await self.bus.publish(f"bars.{bar['timeframe']}.{bar['symbol']}", {k: (str(v) if isinstance(v, datetime) else v) for k, v in bar.items()})
        if len(self._pending) >= 50:
            self.flush_to_db()

    def flush_to_db(self) -> int:
        if not self.repo or not self._pending:
            self._pending.clear()
            return 0
        df = pd.DataFrame(self._pending)
        n = 0
        for (sym, tf), g in df.groupby(["symbol", "timeframe"]):
            g = g.set_index(pd.DatetimeIndex(g["ts"], name="ts"))
            n += self.repo.upsert_bars(sym, tf, g[["open", "high", "low", "close", "volume", "spread"]], self.source)
        self._pending.clear()
        return n

    async def run(self, stop_after: int | None = None) -> FeedHealth:
        self.health.started_at = utcnow()
        attempts = 0
        while True:
            try:
                self.health.connected = True
                async for q in self.feed_factory():
                    await self._handle(q)
                    if stop_after and self.health.quotes >= stop_after:
                        break
                break  # feed ended normally (replay)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.health.connected = False
                self.health.errors += 1
                attempts += 1
                if self.bus:
                    await self.bus.publish("system.health", {"component": "data_feed", "status": "DISCONNECTED", "error": str(exc)})
                if attempts > self.max_reconnects:
                    log.error("feed failed permanently: %s", exc)
                    raise
                self.health.reconnects += 1
                await asyncio.sleep(min(60, 2**attempts))
        for bar in self.agg.flush():
            await self._bar(bar)
        self.flush_to_db()
        self.health.connected = False
        return self.health
