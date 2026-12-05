"""Institutional audit trail: append-only, SHA-256 hash-chained.

Each record's hash = sha256(prev_hash + canonical_json(record)). `verify_chain` detects
any modification, deletion or reordering. Records are written to the database and,
optionally, mirrored to a JSONL file for offline retention.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select

from .db.repo import Repository
from .db.schema import AuditRow
from .models import utcnow

GENESIS = "0" * 64


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str, separators=(",", ":"))


def _hash(prev: str, ts: datetime, event_type: str, entity_id: str | None, correlation_id: str | None, payload: dict) -> str:
    # canonical UTC timestamp: databases may return the same instant in a session time zone
    ts = (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    body = _canon({"ts": ts.isoformat(), "event_type": event_type, "entity_id": entity_id, "correlation_id": correlation_id, "payload": payload})
    return hashlib.sha256((prev + body).encode()).hexdigest()


class AuditTrail:
    def __init__(self, repo: Repository, jsonl_path: str | Path | None = None) -> None:
        self.repo = repo
        self.jsonl = Path(jsonl_path) if jsonl_path else None
        self._lock = threading.Lock()
        with repo.Session() as s:
            last = s.scalars(select(AuditRow).order_by(AuditRow.seq.desc()).limit(1)).first()
            self._last_hash = last.hash if last else GENESIS

    def record(self, event_type: str, payload: dict, entity_id: str | None = None, correlation_id: str | None = None, ts: datetime | None = None) -> str:
        payload = json.loads(_canon(payload))  # normalise to JSON types
        with self._lock:
            ts = ts or utcnow()
            h = _hash(self._last_hash, ts, event_type, entity_id, correlation_id, payload)
            with self.repo.Session.begin() as s:
                s.add(AuditRow(ts=ts, event_type=event_type, entity_id=entity_id, correlation_id=correlation_id,
                               payload=payload, prev_hash=self._last_hash, hash=h))
            if self.jsonl:
                self.jsonl.parent.mkdir(parents=True, exist_ok=True)
                with self.jsonl.open("a") as fh:
                    fh.write(_canon({"ts": ts.isoformat(), "event_type": event_type, "entity_id": entity_id,
                                     "correlation_id": correlation_id, "payload": payload, "prev_hash": self._last_hash, "hash": h}) + "\n")
            self._last_hash = h
            return h

    def verify_chain(self) -> tuple[bool, int, str | None]:
        """Returns (ok, records_checked, first_bad_seq_or_None)."""
        prev = GENESIS
        n = 0
        with self.repo.Session() as s:
            for row in s.scalars(select(AuditRow).order_by(AuditRow.seq)):
                ts = row.ts if row.ts.tzinfo else row.ts.replace(tzinfo=timezone.utc)
                expect = _hash(prev, ts, row.event_type, row.entity_id, row.correlation_id, row.payload)
                if row.prev_hash != prev or row.hash != expect:
                    return False, n, str(row.seq)
                prev = row.hash
                n += 1
        return True, n, None

    def trail(self, correlation_id: str) -> list[dict]:
        """Reconstruct a decision: every record sharing a correlation id (e.g. a signal id)."""
        with self.repo.Session() as s:
            rows = s.scalars(select(AuditRow).where(AuditRow.correlation_id == correlation_id).order_by(AuditRow.seq)).all()
            return [dict(seq=r.seq, ts=r.ts, event_type=r.event_type, entity_id=r.entity_id, payload=r.payload) for r in rows]

    def recent(self, limit: int = 100) -> list[dict]:
        with self.repo.Session() as s:
            rows = s.scalars(select(AuditRow).order_by(AuditRow.seq.desc()).limit(limit)).all()
            return [dict(seq=r.seq, ts=r.ts, event_type=r.event_type, entity_id=r.entity_id, correlation_id=r.correlation_id, payload=r.payload) for r in rows]
