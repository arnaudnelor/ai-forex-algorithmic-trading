"""qterminal CLI.

  qterminal serve  [--host 127.0.0.1 --port 8000] [--replay]   start API + dashboards
  qterminal replay [--start-frac 0.7]                            end-to-end simulation only
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from qcore.logging_setup import setup_logging

ROOT = Path(__file__).resolve().parents[4]


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser("qterminal")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--replay", action="store_true", help="run the historical simulation at startup")
    s.add_argument("--csv", default=str(ROOT / "data" / "raw" / "yahoo_daily"))
    r = sub.add_parser("replay")
    r.add_argument("--start-frac", type=float, default=0.7)
    r.add_argument("--csv", default=str(ROOT / "data" / "raw" / "yahoo_daily"))
    a = p.parse_args(argv)
    setup_logging("INFO")
    from .ecosystem import Ecosystem

    eco = Ecosystem()
    print(json.dumps(eco.bootstrap(a.csv), default=str))
    eco.calibrate_signals()
    if a.cmd == "replay":
        res = asyncio.run(eco.replay(a.start_frac))
        print(json.dumps(vars(res), indent=2, default=str))
        return
    import uvicorn

    from .api import create_app

    app = create_app(eco)
    if a.replay:
        @app.on_event("startup")
        async def _go():
            asyncio.create_task(eco.replay())
    uvicorn.run(app, host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
