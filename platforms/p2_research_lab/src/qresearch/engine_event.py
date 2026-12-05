"""Event-driven backtester for strategies with explicit stops/targets (scalping, breakouts).

Uses the SAME FillSimulator and Ledger as the execution platform's simulated broker, so a
strategy's accounting is identical in research and in simulation/paper trading.

Bar loop (decision on close of bar i, action from bar i+1):
  1. at OPEN of i+1: requested exits (market), then pending MARKET entries
  2. during i+1: pending STOP/LIMIT entries if touched (fill at trigger +/- costs, gaps at open)
  3. during i+1: stop-loss / take-profit for every position (pessimistic tie-break)
  4. at CLOSE of i+1: trailing stops tighten, time exits counted, equity marked, strategy called
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from qcore.costs import CostModel
from qcore.fillsim import BarPx, FillSimulator
from qcore.fx import conversion_rate, units_for_risk
from qcore.instruments import REGISTRY
from qcore.ledger import Ledger
from qcore.metrics import PerformanceReport, performance_report
from qcore.models import ClosedTrade, Fill, OrderType, Side
from qcore.timeutil import BARS_PER_YEAR, session_label

from .engine_portfolio import align_panel


@dataclass
class EntryOrder:
    symbol: str
    side: Side
    stop_loss: float
    take_profit: float | None = None
    order_type: OrderType = OrderType.MARKET
    price: float | None = None  # trigger for STOP / LIMIT entries
    risk_fraction: float = 0.005  # fraction of equity lost if the stop is hit (before costs)
    trailing_stop_pips: float | None = None
    max_bars: int | None = None  # time exit
    valid_bars: int = 1
    tag: str = ""


@dataclass
class ExitOrder:
    symbol: str
    reason: str = "signal_exit"


@dataclass
class BarContext:
    i: int
    ts: pd.Timestamp
    equity: float
    positions: dict[str, object]
    data: dict[str, pd.DataFrame]

    def has_position(self, symbol: str) -> bool:
        return symbol in self.positions


class EventStrategy:
    strategy_id = "event_base"
    timeframe = "M1"

    def prepare(self, data: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
        return data

    def on_bar(self, ctx: BarContext) -> list[EntryOrder | ExitOrder]:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass
class EventResult:
    equity: pd.Series
    trades: list[ClosedTrade]
    fills: list[Fill]
    timeframe: str
    total_costs: float
    traded_notional: float
    assumed_spread: bool
    rejected: dict[str, int] = field(default_factory=dict)
    report: PerformanceReport = field(init=False)

    def __post_init__(self) -> None:
        self.report = performance_report(self.equity, BARS_PER_YEAR[self.timeframe], self.trades, self.total_costs, self.traded_notional)

    @property
    def returns(self) -> pd.Series:
        return self.equity.pct_change().fillna(0.0)


class EventBacktester:
    def __init__(self, cost: CostModel, initial_equity: float = 100_000.0, max_leverage: float = 20.0,
                 max_open_positions: int = 5, fx_mids: dict[str, pd.Series] | None = None) -> None:
        self.cost = cost
        self.fs = FillSimulator(cost)
        self.initial_equity = initial_equity
        self.max_leverage = max_leverage
        self.max_open = max_open_positions
        self.fx_mids = fx_mids or {}

    def run(self, strategy: EventStrategy, data: dict[str, pd.DataFrame]) -> EventResult:
        data = strategy.prepare(align_panel(data))
        syms = list(data)
        idx = data[syms[0]].index
        n = len(idx)
        arr = {s: {k: data[s][k].to_numpy(dtype=float) for k in ("open", "high", "low", "close")} for s in syms}
        spread_meas = {s: data[s]["spread"].to_numpy(dtype=float) if "spread" in data[s] else np.full(n, np.nan) for s in syms}
        atr_arr = {s: data[s]["atr"].to_numpy(dtype=float) if "atr" in data[s] else np.full(n, np.nan) for s in syms}
        tradable = {s: data[s]["tradable"].to_numpy() for s in syms}
        conv = {s: arr[s]["close"] for s in syms} | {s: v.reindex(idx).ffill().to_numpy() for s, v in self.fx_mids.items()}
        intraday = strategy.timeframe not in ("D1", "W1")
        ledger = Ledger(self.initial_equity, self.cost.account_ccy)
        sid = strategy.strategy_id
        pending: list[tuple[EntryOrder, int]] = []
        exits: list[ExitOrder] = []
        bars_held: dict[str, int] = {}
        max_bars: dict[str, int | None] = {}
        equity = np.empty(n)
        rejected: dict[str, int] = {}
        assumed = all(np.isnan(v).all() for v in spread_meas.values())

        def mids_at(i: int) -> dict[str, float]:
            return {s: float(v[i]) for s, v in conv.items() if v[i] == v[i]}

        def spread_pips(s: str, i: int) -> float:
            inst = REGISTRY.get(s)
            sp = spread_meas[s][i]
            sess = session_label(idx[i].to_pydatetime()) if (intraday and self.cost.use_session_multiplier and sp != sp) else None
            return self.cost.spread_pips(inst, sp if sp == sp else None, sess)

        def do_fill(s: str, side: Side, units: float, price: float, expected: float, ts: datetime, reason: str, i: int,
                    sl=None, tp=None, trail=None, risk=None) -> None:
            inst = REGISTRY.get(s)
            f = Fill(order_id=f"{sid}-{s}-{i}-{reason}", symbol=s, side=side, units=units, price=price, ts=ts, reason=reason,
                     expected_price=expected, slippage_pips=abs(inst.to_pips(price - expected)))
            tr = ledger.apply_fill(f, sid, mids_at(i), self.cost, spread_pips(s, i), sl, tp, trail, risk)
            if tr is not None:
                bars_held.pop(s, None)
                max_bars.pop(s, None)

        equity[0] = self.initial_equity
        for i in range(1, n):
            ts = idx[i].to_pydatetime()
            # 1. exits requested on previous close -> market at open
            for ex in exits:
                pos = ledger.position(ex.symbol, sid)
                if pos is None or not tradable[ex.symbol][i]:
                    continue
                inst = REGISTRY.get(ex.symbol)
                side = Side.SELL if pos.units > 0 else Side.BUY
                px, touch = self.fs.market_fill_price(inst, side, arr[ex.symbol]["open"][i], spread_pips(ex.symbol, i), atr_arr[ex.symbol][i - 1])
                do_fill(ex.symbol, side, abs(pos.units), px, touch, ts, ex.reason, i)
            exits = []
            # time exits
            for s in list(bars_held):
                mb = max_bars.get(s)
                pos = ledger.position(s, sid)
                if pos is not None and mb is not None and bars_held[s] >= mb and tradable[s][i]:
                    inst = REGISTRY.get(s)
                    side = Side.SELL if pos.units > 0 else Side.BUY
                    px, touch = self.fs.market_fill_price(inst, side, arr[s]["open"][i], spread_pips(s, i))
                    do_fill(s, side, abs(pos.units), px, touch, ts, "time_exit", i)
            # 2. entries
            still: list[tuple[EntryOrder, int]] = []
            for od, age in pending:
                s = od.symbol
                if ledger.position(s, sid) is not None or not tradable[s][i]:
                    continue
                if len(ledger.positions) >= self.max_open:
                    rejected["max_open_positions"] = rejected.get("max_open_positions", 0) + 1
                    continue
                inst = REGISTRY.get(s)
                o_, h_, l_ = arr[s]["open"][i], arr[s]["high"][i], arr[s]["low"][i]
                spips = spread_pips(s, i)
                trigger = None
                if od.order_type is OrderType.MARKET:
                    trigger = o_
                elif od.order_type is OrderType.STOP:
                    if od.side is Side.BUY and h_ >= od.price:
                        trigger = max(o_, od.price)
                    elif od.side is Side.SELL and l_ <= od.price:
                        trigger = min(o_, od.price)
                elif od.order_type is OrderType.LIMIT:
                    if od.side is Side.BUY and l_ <= od.price:
                        trigger = min(o_, od.price)
                    elif od.side is Side.SELL and h_ >= od.price:
                        trigger = max(o_, od.price)
                if trigger is None:
                    if age + 1 < od.valid_bars:
                        still.append((od, age + 1))
                    continue
                px, touch = self.fs.market_fill_price(inst, od.side, trigger, spips, atr_arr[s][i - 1] if od.order_type is OrderType.STOP else None)
                dist = abs(px - od.stop_loss)
                wrong_side = (od.side is Side.BUY and od.stop_loss >= px) or (od.side is Side.SELL and od.stop_loss <= px)
                if dist <= 0 or wrong_side:
                    rejected["stop_on_wrong_side"] = rejected.get("stop_on_wrong_side", 0) + 1
                    continue
                eq_now = ledger.equity(mids_at(i - 1))
                mids = mids_at(i - 1)
                units = units_for_risk(inst, od.risk_fraction * eq_now, dist, self.cost.account_ccy, mids)
                max_units = self.max_leverage * eq_now / (px * conversion_rate(inst.quote, self.cost.account_ccy, mids))
                units = float(np.floor(min(units, max_units) + 1e-6))  # tolerance for float noise
                if units < inst.min_units:
                    rejected["size_below_minimum"] = rejected.get("size_below_minimum", 0) + 1
                    continue
                risk_amt = units * dist * conversion_rate(inst.quote, self.cost.account_ccy, mids)
                do_fill(s, od.side, units, px, touch, ts, "entry", i, od.stop_loss, od.take_profit, od.trailing_stop_pips, risk_amt)
                bars_held[s] = 0
                max_bars[s] = od.max_bars
            pending = still
            # 3. stops / targets
            for (s, _), pos in list(ledger.positions.items()):
                if not tradable[s][i]:
                    continue
                inst = REGISTRY.get(s)
                bar = BarPx(arr[s]["open"][i], arr[s]["high"][i], arr[s]["low"][i], arr[s]["close"][i], spread_pips(s, i), atr_arr[s][i - 1])
                hit = self.fs.check_exit_bar(inst, pos, bar)
                if hit:
                    side = Side.SELL if pos.units > 0 else Side.BUY
                    do_fill(s, side, abs(pos.units), hit.price, hit.expected_price, ts, hit.reason, i)
            # 4. close-of-bar housekeeping
            for (s, _), pos in ledger.positions.items():
                bars_held[s] = bars_held.get(s, 0) + 1
                if pos.trailing_stop_pips:
                    fav = arr[s]["high"][i] if pos.units > 0 else arr[s]["low"][i]
                    pos.stop_loss = self.fs.trail(REGISTRY.get(s), pos, fav)
            mids = mids_at(i)
            equity[i] = ledger.equity(mids)
            ctx = BarContext(i, idx[i], equity[i], {p.symbol: p for p in ledger.positions.values()}, data)
            for od in strategy.on_bar(ctx):
                if isinstance(od, ExitOrder):
                    exits.append(od)
                else:
                    pending.append((od, 0))

        return EventResult(
            equity=pd.Series(equity, index=idx, name="equity"), trades=ledger.closed, fills=ledger.fills,
            timeframe=strategy.timeframe, total_costs=ledger.total_commission + ledger.total_spread_cost,
            traded_notional=ledger.traded_notional, assumed_spread=assumed, rejected=rejected,
        )
