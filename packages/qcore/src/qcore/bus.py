"""Event bus. In-process by default; Redis pub/sub when QF_REDIS_URL is set so separate
processes (data collector, signal engine, execution, terminal) can run independently.

Topics used across the ecosystem:
  quotes.<SYMBOL>, bars.<TF>.<SYMBOL>, signals, orders, fills, positions, risk.alerts,
  risk.state, system.health, calendar
"""
from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)
Handler = Callable[[str, dict], Awaitable[None] | None]


class EventBus:
    async def publish(self, topic: str, message: dict) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def subscribe(self, pattern: str, handler: Handler) -> None:  # pragma: no cover - interface
        raise NotImplementedError


class InMemoryBus(EventBus):
    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self.published = 0
        self.errors = 0

    def subscribe(self, pattern: str, handler: Handler) -> None:
        self._subs[pattern].append(handler)

    async def publish(self, topic: str, message: dict) -> None:
        self.published += 1
        for pattern, handlers in list(self._subs.items()):
            if fnmatch.fnmatch(topic, pattern):
                for h in handlers:
                    try:
                        res = h(topic, message)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception:  # a faulty subscriber must not break publishers
                        self.errors += 1
                        log.exception("bus handler failed for %s", topic)


class RedisBus(EventBus):
    """Redis pub/sub bus (requires `redis` package and a reachable server)."""

    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(url, decode_responses=True)
        self._local = InMemoryBus()
        self._task: asyncio.Task | None = None
        self._patterns: set[str] = set()

    def subscribe(self, pattern: str, handler: Handler) -> None:
        self._patterns.add(pattern)
        self._local.subscribe(pattern, handler)

    async def publish(self, topic: str, message: dict) -> None:
        await self._redis.publish(topic, json.dumps(message, default=str))

    async def start(self) -> None:
        pubsub = self._redis.pubsub()
        await pubsub.psubscribe(*self._patterns or {"*"})

        async def _loop() -> None:
            async for msg in pubsub.listen():
                if msg.get("type") != "pmessage":
                    continue
                try:
                    payload: Any = json.loads(msg["data"])
                except (TypeError, json.JSONDecodeError):
                    continue
                await self._local.publish(msg["channel"], payload)

        self._task = asyncio.create_task(_loop())

    async def ping(self) -> bool:
        return bool(await self._redis.ping())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
        await self._redis.aclose()


def make_bus(redis_url: str | None) -> EventBus:
    return RedisBus(redis_url) if redis_url else InMemoryBus()
