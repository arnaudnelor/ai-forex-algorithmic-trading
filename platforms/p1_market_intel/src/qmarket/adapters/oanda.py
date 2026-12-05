"""OANDA v20 REST adapter (market data). Execution lives in qexec.brokers.oanda.

Requires: QF_OANDA_TOKEN (personal access token from the OANDA hub) and
QF_OANDA_ACCOUNT_ID. Practice environment by default:
  REST   https://api-fxpractice.oanda.com
  STREAM https://stream-fxpractice.oanda.com
Status: written against the public v20 documentation; NOT exercised against the live
service from the build sandbox. Parsers are unit-tested with schema-shaped fixtures.
"""
from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime

import pandas as pd

from qcore.instruments import REGISTRY, normalize_symbol
from qcore.models import Quote

log = logging.getLogger(__name__)
URLS = {
    "practice": ("https://api-fxpractice.oanda.com", "https://stream-fxpractice.oanda.com"),
    "live": ("https://api-fxtrade.oanda.com", "https://stream-fxtrade.oanda.com"),
}
GRAN = {"M1": "M1", "M5": "M5", "M15": "M15", "M30": "M30", "H1": "H1", "H4": "H4", "D1": "D", "W1": "W"}


class MissingCredentials(RuntimeError):
    pass


def parse_candles(payload: dict) -> pd.DataFrame:
    """Candles requested with price=BA -> mid OHLC + spread (close ask - close bid)."""
    rows, idx = [], []
    for c in payload.get("candles", []):
        if not c.get("complete", False):
            continue  # never store a still-forming candle
        b, a = c["bid"], c["ask"]
        bo, bh, bl, bc = (float(b[k]) for k in "ohlc")
        ao, ah, al, ac = (float(a[k]) for k in "ohlc")
        rows.append(dict(open=(bo + ao) / 2, high=(bh + ah) / 2, low=(bl + al) / 2, close=(bc + ac) / 2,
                         spread=ac - bc, volume=float(c.get("volume", 0))))
        idx.append(pd.Timestamp(c["time"]))
    df = pd.DataFrame(rows, index=pd.DatetimeIndex(idx, name="ts"))
    if len(df):
        df.index = df.index.tz_convert("UTC")
    df.attrs["source"] = "oanda"
    return df


def parse_price_line(line: str) -> Quote | None:
    msg = json.loads(line)
    if msg.get("type") != "PRICE" or not msg.get("bids") or not msg.get("asks"):
        return None  # HEARTBEAT or malformed
    return Quote(symbol=normalize_symbol(msg["instrument"]), ts=pd.Timestamp(msg["time"]).to_pydatetime(),
                 bid=float(msg["bids"][0]["price"]), ask=float(msg["asks"][0]["price"]), source="oanda")


class OandaMarketData:
    def __init__(self, token: str | None, account_id: str | None, environment: str = "practice") -> None:
        if not token or not account_id:
            raise MissingCredentials("OANDA requires QF_OANDA_TOKEN and QF_OANDA_ACCOUNT_ID (free practice account works)")
        self.rest, self.stream_url = URLS[environment]
        self.account_id = account_id
        self._headers = {"Authorization": f"Bearer {token}", "Accept-Datetime-Format": "RFC3339"}

    async def candles(self, symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        import httpx

        inst = REGISTRY.get(symbol).oanda
        frames, cursor = [], start
        async with httpx.AsyncClient(base_url=self.rest, headers=self._headers, timeout=30) as client:
            while cursor < end:
                r = await client.get(f"/v3/instruments/{inst}/candles", params={
                    "granularity": GRAN[timeframe], "price": "BA", "from": cursor.isoformat(), "count": 5000})
                r.raise_for_status()
                df = parse_candles(r.json())
                if df.empty:
                    break
                frames.append(df)
                nxt = df.index[-1].to_pydatetime()
                if nxt <= cursor:
                    break
                cursor = nxt
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames)
        return out[~out.index.duplicated()].loc[:end]

    async def stream(self, symbols: list[str]) -> AsyncIterator[Quote]:
        import httpx

        insts = ",".join(REGISTRY.get(s).oanda for s in symbols)
        async with httpx.AsyncClient(base_url=self.stream_url, headers=self._headers, timeout=None) as client:
            async with client.stream("GET", f"/v3/accounts/{self.account_id}/pricing/stream", params={"instruments": insts}) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line:
                        q = parse_price_line(line)
                        if q:
                            yield q
