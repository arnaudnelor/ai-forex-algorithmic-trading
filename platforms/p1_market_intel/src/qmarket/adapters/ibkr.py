"""Interactive Brokers market data via ib_async (TWS / IB Gateway must be running).

Requires: `pip install ib_async`, TWS or IB Gateway with API enabled
(paper: TWS port 7497 / Gateway 4002), and IBKR FX market data permissions.
Status: implemented against ib_async's documented API; NOT exercised from the sandbox.
Notes from IBKR docs (verify for your account):
- IdealPro orders below ~USD 25k equivalent are odd lots and are routed to a
  small-order venue with slightly worse prices.
- IBKR Canada restricts API order entry for products traded on Canadian marketplaces;
  spot FX via IdealPro is not a Canadian marketplace product, but confirm eligibility
  with IBKR for your specific account before relying on it.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pandas as pd

from qcore.instruments import normalize_symbol
from qcore.models import Quote, utcnow

BAR_SIZES = {"M1": "1 min", "M5": "5 mins", "M15": "15 mins", "H1": "1 hour", "D1": "1 day"}


class IBKRMarketData:
    def __init__(self, host: str = "127.0.0.1", port: int = 7497, client_id: int = 17) -> None:
        try:
            from ib_async import IB  # noqa: F401
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("ib_async not installed: pip install ib_async") from exc
        self.host, self.port, self.client_id = host, port, client_id
        self.ib = None

    async def connect(self) -> None:
        from ib_async import IB

        self.ib = IB()
        await self.ib.connectAsync(self.host, self.port, clientId=self.client_id, timeout=10)

    async def history(self, symbol: str, timeframe: str = "M1", duration: str = "1 D", what: str = "MIDPOINT") -> pd.DataFrame:
        from ib_async import Forex, util

        assert self.ib is not None, "call connect() first"
        bars = await self.ib.reqHistoricalDataAsync(Forex(symbol), endDateTime="", durationStr=duration,
                                                     barSizeSetting=BAR_SIZES[timeframe], whatToShow=what, useRTH=False, formatDate=2)
        df = util.df(bars)
        if df is None or df.empty:
            return pd.DataFrame()
        df = df.set_index(pd.DatetimeIndex(pd.to_datetime(df["date"], utc=True), name="ts"))[["open", "high", "low", "close"]]
        df.attrs["source"] = "ibkr"
        return df

    async def stream(self, symbols: list[str]) -> AsyncIterator[Quote]:
        from ib_async import Forex

        assert self.ib is not None, "call connect() first"
        tickers = {self.ib.reqMktData(Forex(s), "", False, False): normalize_symbol(s) for s in symbols}
        queue: asyncio.Queue[Quote] = asyncio.Queue()

        def on_pending(pending) -> None:
            for t in pending:
                if t in tickers and t.bid and t.ask and t.bid > 0 and t.ask > 0:
                    queue.put_nowait(Quote(symbol=tickers[t], ts=t.time or utcnow(), bid=float(t.bid), ask=float(t.ask), source="ibkr"))

        self.ib.pendingTickersEvent += on_pending
        try:
            while True:
                yield await queue.get()
        finally:
            self.ib.pendingTickersEvent -= on_pending
