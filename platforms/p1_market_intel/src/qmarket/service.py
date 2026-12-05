"""MarketIntelService: the façade other platforms (and the terminal) use."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from qcore.audit import AuditTrail
from qcore.db import Repository
from qcore.instruments import REGISTRY
from qcore.models import utcnow
from qcore.timeutil import infer_timeframe, session_label

from .adapters.calendar import load_calendar_csv, parse_forexfactory
from .adapters.csv_files import load_folder
from .analytics import classify_regime, correlation_matrix, strength_snapshot, volatility_profile
from .validation import DataValidator, QualityReport, clean_bars, detect_snapshot_close, rebuild_snapshot_bars

log = logging.getLogger(__name__)


class MarketIntelService:
    def __init__(self, repo: Repository, audit: AuditTrail | None = None, validator: DataValidator | None = None,
                 rebuild_snapshots: bool = True) -> None:
        self.repo = repo
        self.rebuild_snapshots = rebuild_snapshots
        self.audit = audit
        self.validator = validator or DataValidator()

    # ------------------------------------------------------------------ ingestion
    def ingest(self, symbol: str, df: pd.DataFrame, source: str, timeframe: str | None = None, store_on_fail: bool = False) -> QualityReport:
        tf = timeframe or df.attrs.get("timeframe") or infer_timeframe(df.index)
        inst = REGISTRY.get(symbol)
        raw_report = self.validator.validate_bars(df, symbol, tf, source, inst.pip_size)
        cleaned, clean_log = clean_bars(df)
        art = detect_snapshot_close(cleaned)
        if art["detected"] and self.rebuild_snapshots:
            cleaned = rebuild_snapshot_bars(cleaned)
            clean_log["rebuilt_from_snapshots"] = True
            clean_log["snapshot_artifact"] = art
            source = f"{source}_rebuilt"
        report = self.validator.validate_bars(cleaned, symbol, tf, source, inst.pip_size)
        payload = report.to_dict() | {"raw_report": raw_report.to_dict(), "cleaning": clean_log}
        self.repo.save_quality_report(symbol, tf, source, report.passed, report.score, payload)
        if report.passed or store_on_fail:
            n = self.repo.upsert_bars(symbol, tf, cleaned, source, df.attrs.get("price_type", "mid"))
            log.info("ingested %s %s: %d bars (%s)", symbol, tf, n, report.summary())
        else:
            log.error("NOT stored (critical data quality failure): %s", report.summary())
        if self.audit:
            self.audit.record("data_ingested", {"symbol": symbol, "timeframe": tf, "source": source, "rows": len(cleaned),
                                                "passed": report.passed, "score": report.score, "cleaning": clean_log}, entity_id=symbol)
        return report

    def ingest_yahoo_folder(self, folder: str | Path) -> list[QualityReport]:
        return [self.ingest(sym, df, "yahoo_csv", "D1") for sym, df in load_folder(folder).items()]

    def ingest_calendar(self, events: list[dict]) -> int:
        return self.repo.upsert_events(events)

    def ingest_calendar_csv(self, path: str | Path) -> int:
        return self.ingest_calendar(load_calendar_csv(path))

    def ingest_forexfactory_payload(self, items: list[dict]) -> int:
        return self.ingest_calendar(parse_forexfactory(items))

    # ------------------------------------------------------------------ queries
    def load(self, symbols: list[str], timeframe: str, start: datetime | None = None, end: datetime | None = None) -> dict[str, pd.DataFrame]:
        out = {}
        for s in symbols:
            df = self.repo.load_bars(s, timeframe, start, end)
            if len(df):
                df.attrs["timeframe"] = timeframe
                out[s] = df
        return out

    def available_symbols(self, timeframe: str) -> list[str]:
        return sorted({r["symbol"] for r in self.repo.bar_inventory() if r["timeframe"] == timeframe})

    def upcoming_events(self, hours: int = 48, now: datetime | None = None) -> list[dict]:
        now = now or utcnow()
        return self.repo.load_events(now - timedelta(hours=2), now + timedelta(hours=hours))

    def snapshot(self, timeframe: str = "D1", symbols: list[str] | None = None, now: datetime | None = None) -> dict:
        """Everything Dashboard 1 needs, computed from stored data only."""
        symbols = symbols or self.available_symbols(timeframe)
        data = self.load(symbols, timeframe)
        now = now or utcnow()
        pairs = []
        for s, df in data.items():
            if len(df) < 30:
                continue
            inst = REGISTRY.get(s)
            last, prev = df.iloc[-1], df.iloc[-2]
            measured = pd.notna(last.get("spread")) if "spread" in df else False
            spread_pips = inst.to_pips(last["spread"]) if measured else inst.assumed_spread_pips
            reg = classify_regime(df)
            pairs.append({
                "symbol": s, "ts": str(df.index[-1]), "close": float(last["close"]),
                "change_pct": float(last["close"] / prev["close"] - 1) * 100,
                "bid": float(last["close"] - inst.from_pips(spread_pips) / 2),
                "ask": float(last["close"] + inst.from_pips(spread_pips) / 2),
                "spread_pips": round(float(spread_pips), 2), "spread_source": "measured" if measured else "assumed",
                "volatility": volatility_profile(df, s, timeframe), "regime": reg.to_dict(),
                "source": df.attrs.get("source"),
            })
        closes = {s: df["close"] for s, df in data.items()}
        corr = correlation_matrix(closes, 60) if len(closes) >= 2 else pd.DataFrame()
        return {
            "timeframe": timeframe,
            "as_of": str(max((df.index[-1] for df in data.values()), default=None)),
            "session_now": session_label(now),
            "pairs": pairs,
            "currency_strength": strength_snapshot(closes, 20) if closes else [],
            "correlation": {"symbols": list(corr.columns), "matrix": corr.round(3).values.tolist()} if len(corr) else None,
            "economic_events": self.upcoming_events(now=now),
            "data_quality": self.repo.latest_quality_reports(),
        }
