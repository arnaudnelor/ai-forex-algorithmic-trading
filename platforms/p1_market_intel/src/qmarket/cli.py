"""qmarket CLI.

  qmarket ingest-yahoo  <folder>                      import yfinance CSVs (D1)
  qmarket dukascopy     EURUSD 2025-01-06 2025-01-10  download ticks -> M1 bars -> DB
  qmarket calendar-ff                                 fetch ForexFactory weekly calendar
  qmarket calendar-csv  <file.csv>                    import a manual calendar
  qmarket quality                                     print latest data-quality reports
  qmarket oanda-candles EURUSD M1 2025-01-06 2025-01-07   (needs QF_OANDA_TOKEN)
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone

from qcore.audit import AuditTrail
from qcore.config import get_settings
from qcore.db import Repository, init_db, make_engine
from qcore.logging_setup import setup_logging

from .service import MarketIntelService


def _svc() -> MarketIntelService:
    st = get_settings()
    st.data_dir.mkdir(parents=True, exist_ok=True)
    eng = make_engine(st.database_url)
    init_db(eng)
    repo = Repository(eng)
    return MarketIntelService(repo, AuditTrail(repo))


def _d(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def main(argv: list[str] | None = None) -> None:
    setup_logging()
    p = argparse.ArgumentParser("qmarket")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ingest-yahoo"); a.add_argument("folder")
    d = sub.add_parser("dukascopy"); d.add_argument("symbol"); d.add_argument("start"); d.add_argument("end")
    d.add_argument("--cache", default="data/raw/dukascopy"); d.add_argument("--store-ticks", action="store_true")
    sub.add_parser("calendar-ff")
    c = sub.add_parser("calendar-csv"); c.add_argument("path")
    sub.add_parser("quality")
    o = sub.add_parser("oanda-candles"); o.add_argument("symbol"); o.add_argument("timeframe"); o.add_argument("start"); o.add_argument("end")
    args = p.parse_args(argv)
    svc = _svc()

    if args.cmd == "ingest-yahoo":
        for r in svc.ingest_yahoo_folder(args.folder):
            print(r.summary())
    elif args.cmd == "dukascopy":
        from .adapters.dukascopy import DukascopyDownloader, ticks_to_bars
        from .validation import DataValidator

        ticks = asyncio.run(DukascopyDownloader(args.cache).download_ticks(args.symbol, _d(args.start), _d(args.end)))
        print(DataValidator().validate_ticks(ticks, args.symbol, "dukascopy").summary())
        if args.store_ticks:
            svc.repo.insert_ticks(args.symbol, ticks, "dukascopy")
        bars = ticks_to_bars(ticks)
        print(svc.ingest(args.symbol, bars, "dukascopy", "M1").summary())
    elif args.cmd == "calendar-ff":
        from .adapters.calendar import fetch_forexfactory

        print(f"stored {svc.ingest_calendar(asyncio.run(fetch_forexfactory()))} events")
    elif args.cmd == "calendar-csv":
        print(f"stored {svc.ingest_calendar_csv(args.path)} events")
    elif args.cmd == "quality":
        print(json.dumps([{k: v for k, v in r.items() if k != "report"} for r in svc.repo.latest_quality_reports()], default=str, indent=2))
    elif args.cmd == "oanda-candles":
        from .adapters.oanda import OandaMarketData

        st = get_settings()
        md = OandaMarketData(st.oanda_token.get_secret_value() if st.oanda_token else None, st.oanda_account_id, st.oanda_environment)
        df = asyncio.run(md.candles(args.symbol, args.timeframe, _d(args.start), _d(args.end)))
        print(svc.ingest(args.symbol, df, "oanda", args.timeframe).summary())


if __name__ == "__main__":
    main()
