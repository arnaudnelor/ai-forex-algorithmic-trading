"""Terminal API gateway (FastAPI). OpenAPI docs at /docs, schema at /openapi.json.

Security: if QF_API_TOKEN is set, every /api and /ws request needs
'Authorization: Bearer <token>' (or ?token= for WebSocket). Bind to 127.0.0.1 unless you
front it with TLS + auth. Secrets are never returned by any endpoint.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from qcore.jsonutil import jsonable

from .ecosystem import Ecosystem

log = logging.getLogger(__name__)
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class StudyRequest(BaseModel):
    strategy_id: str
    walk_forward: bool = False


class ResetRequest(BaseModel):
    operator: str
    reason: str


class StopRequest(BaseModel):
    reason: str = "manual emergency stop from terminal"
    flatten: bool = False


def create_app(eco: Ecosystem) -> FastAPI:
    app = FastAPI(title="QuantForge Terminal API", version="0.1.0",
                  description="Unified API over market intelligence, research, signals, execution, risk and monitoring.")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])
    token = eco.settings.api_token.get_secret_value() if eco.settings.api_token else None

    def auth(authorization: str | None = Header(default=None)) -> None:
        if token and not (authorization and hmac.compare_digest(authorization, f"Bearer {token}")):
            raise HTTPException(401, "invalid or missing token")

    api = Depends(auth)
    ws_clients: set[WebSocket] = set()

    async def fanout(topic: str, msg: dict) -> None:
        dead = []
        for ws in ws_clients:
            try:
                await ws.send_text(json.dumps({"topic": topic, "data": jsonable(msg)}))
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_clients.discard(ws)

    for pattern in ("signals", "orders", "risk.*", "system.health", "quotes.*"):
        eco.bus.subscribe(pattern, fanout)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "mode": eco.mode.value, "risk_state": eco.risk.state.value}

    @app.get("/api/market", dependencies=[api])
    async def market():
        return eco.market_snapshot()

    @app.get("/api/market/bars/{symbol}", dependencies=[api])
    async def bars(symbol: str, limit: int = Query(500, le=5000)):
        df = eco.data.get(symbol.upper())
        if df is None:
            raise HTTPException(404, "unknown symbol")
        d = df.tail(limit)
        return [{"time": int(ts.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close} for ts, r in zip(d.index, d.itertuples())]

    @app.get("/api/signals", dependencies=[api])
    async def signals():
        return eco.signals_snapshot()

    @app.get("/api/execution", dependencies=[api])
    async def execution():
        return await eco.execution_snapshot()

    @app.get("/api/performance", dependencies=[api])
    async def performance():
        return eco.performance_snapshot()

    @app.get("/api/risk", dependencies=[api])
    async def risk():
        return eco.risk_snapshot_sync()

    @app.post("/api/risk/emergency-stop", dependencies=[api])
    async def emergency_stop(req: StopRequest):
        inc = await eco.risk.emergency_stop(req.reason)
        res = await eco.oms.emergency_shutdown(req.reason, flatten=req.flatten)
        return jsonable({"incident": inc, "shutdown": res})

    @app.post("/api/risk/reset", dependencies=[api])
    async def reset(req: ResetRequest):
        await eco.risk.reset(req.operator, req.reason)
        eco.oms.blocked = False
        return {"state": eco.risk.state.value}

    @app.get("/api/lab", dependencies=[api])
    async def lab():
        return eco.lab_snapshot()

    @app.post("/api/lab/study", dependencies=[api])
    async def study(req: StudyRequest):
        from qresearch.lab import StudyConfig
        from qresearch.strategies import STRATEGIES

        if req.strategy_id not in STRATEGIES:
            raise HTTPException(404, "unknown strategy")
        cfg = StudyConfig(timeframe=eco.timeframe, run_walk_forward=req.walk_forward, mc_sims=300)
        res = await asyncio.to_thread(eco.lab.study, req.strategy_id, eco.data, cfg, "db")
        return {"strategy_id": req.strategy_id, "decision": res["decision"], "reasons": res["decision_reasons"]}

    @app.get("/api/system", dependencies=[api])
    async def system():
        return await eco.system_snapshot()

    @app.get("/api/audit/{correlation_id}", dependencies=[api])
    async def audit_trail(correlation_id: str):
        return jsonable(eco.audit.trail(correlation_id))

    @app.post("/api/simulation/replay", dependencies=[api])
    async def replay(start_frac: float = 0.7):
        if eco.replay_status.get("state") == "running":
            raise HTTPException(409, "replay already running")
        asyncio.create_task(eco.replay(start_frac))
        return {"started": True}

    @app.get("/api/reports/{name}", dependencies=[api])
    async def report_file(name: str):
        p = (eco.reports.out / name).resolve()
        if eco.reports.out.resolve() not in p.parents or not p.exists():
            raise HTTPException(404, "report not found")
        return FileResponse(p)

    @app.get("/api/reports", dependencies=[api])
    async def report_list():
        out = eco.reports.out
        return sorted(p.name for p in out.glob("*") if p.is_file()) if out.exists() else []

    # ---------------- multi-asset terminal routes (same contract as the Vercel functions) ----------------
    import os
    import re

    market_dir = Path(os.environ.get("QF_MARKET_DATA_DIR", Path(__file__).resolve().parents[4] / "data" / "market"))
    allowed = re.compile(r"^(latest|status|rank_history|research|simulation)\.json$|^snapshots/(index|\d{4}-\d{2}-\d{2})\.json$|^bars/D1/[A-Z0-9_]{1,16}\.json$")

    @app.get("/api/data", dependencies=[api])
    async def market_data(f: str = Query(...)):
        if not allowed.match(f):
            raise HTTPException(400, "file not allowed")
        p = (market_dir / f).resolve()
        if market_dir.resolve() not in p.parents or not p.exists():
            raise HTTPException(404, "not found - run `qmulti scan`")
        return FileResponse(p, media_type="application/json")

    TF = {"1m": ("1m", "7d", None), "5m": ("5m", "60d", None), "15m": ("15m", "60d", None), "30m": ("30m", "60d", None),
          "1h": ("60m", "730d", None), "4h": ("60m", "730d", "4h"), "1d": ("1d", "max", None), "1w": ("1wk", "max", None),
          "1mo": ("1mo", "max", None), "1y": ("1mo", "max", "1YS")}

    @app.get("/api/chart", dependencies=[api])
    async def chart(id: str = Query(..., max_length=16), tf: str = "1d", start: int | None = Query(None, alias="from"), end: int | None = Query(None, alias="to")):
        import json as _json

        import pandas as pd

        from qmulti.providers import YahooProvider
        from qmulti.universe import load_universe

        inst = next((a for a in load_universe() if a.id == id.upper()), None)
        if inst is None:
            raise HTTPException(400, "unknown instrument id")
        if tf not in TF:
            raise HTTPException(400, f"tf must be one of {list(TF)}")
        interval, rng, agg = TF[tf]
        errors = []

        def to_bars(df):
            if agg == "4h":
                df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
            elif agg == "1YS":
                df = df.resample("YS").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
            out = [{"time": int(ts.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close,
                    "volume": None if r.volume != r.volume else r.volume} for ts, r in zip(df.index, df.itertuples())]
            return [b for b in out if (start is None or b["time"] >= start) and (end is None or b["time"] <= end)]

        try:
            b = await asyncio.to_thread(YahooProvider(retries=0).intraday, inst, interval, rng)
            return {"id": inst.id, "tf": tf, "provider": "yahoo", "delay": "delayed (unofficial)", "fetched_at": b.fetched_at, "fallback": False,
                    "errors": [], "bars": to_bars(b.df)}
        except Exception as exc:
            errors.append(str(exc)[:160])
        p = market_dir / "bars" / "D1" / f"{inst.id}.json"
        if tf in ("1d", "1w", "1mo", "1y") and p.exists():
            d = _json.loads(p.read_text())
            df = pd.DataFrame(d["bars"], columns=["t", "open", "high", "low", "close", "volume"])
            df.index = pd.to_datetime(df.pop("t"), unit="s", utc=True)
            rule = {"1w": "W-MON", "1mo": "MS"}.get(tf)
            if rule:
                df = df.resample(rule, label="left", closed="left").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
            return {"id": inst.id, "tf": tf, "provider": f"stored daily bars ({d.get('provider')}, fetched {d.get('fetched_at')})", "delay": "end of day (cached)",
                    "fetched_at": d.get("fetched_at"), "fallback": True, "errors": errors, "bars": to_bars(df)}
        return JSONResponse({"id": inst.id, "tf": tf, "error": "all data sources failed", "errors": errors, "bars": []}, status_code=502)

    @app.websocket("/ws")
    async def ws(websocket: WebSocket, token_q: str | None = Query(default=None, alias="token")):
        if token and not (token_q and hmac.compare_digest(token_q, token)):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        ws_clients.add(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_clients.discard(websocket)

    if FRONTEND.exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith(("api/", "ws")):  # unknown API routes must 404, never fall back to the SPA
                raise HTTPException(404, "not found")
            return FileResponse(FRONTEND / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        async def root():
            return JSONResponse({"message": "frontend not built: cd platforms/p6_terminal/frontend && npm install && npm run build", "docs": "/docs"})

    return app
