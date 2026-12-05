"""Engine/session factory + schema initialisation (TimescaleDB-aware)."""
from __future__ import annotations

import logging

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .schema import HYPERTABLES, Base

log = logging.getLogger(__name__)


def make_engine(url: str, echo: bool = False) -> Engine:
    kwargs: dict = {"echo": echo, "future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(pool_pre_ping=True, pool_size=5, max_overflow=10)
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragma(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

    return engine


def init_db(engine: Engine) -> dict:
    """Create tables; on PostgreSQL try to enable TimescaleDB and convert hypertables.

    Returns a dict describing what was done (reported in system monitoring)."""
    Base.metadata.create_all(engine)
    info = {"dialect": engine.dialect.name, "timescaledb": False, "hypertables": []}
    if engine.dialect.name != "postgresql":
        return info
    with engine.begin() as conn:
        avail = conn.execute(text("SELECT 1 FROM pg_available_extensions WHERE name='timescaledb'")).scalar()
        if not avail:
            log.warning("TimescaleDB extension not available; using plain PostgreSQL tables")
            return info
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb"))
        info["timescaledb"] = True
        for table, col in HYPERTABLES.items():
            conn.execute(text(f"SELECT create_hypertable('{table}', '{col}', if_not_exists => TRUE, migrate_data => TRUE)"))
            info["hypertables"].append(table)
    return info


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False, future=True)
