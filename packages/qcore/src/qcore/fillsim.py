"""Deterministic, conservative fill simulation (shared by P2 backtests and P4 sim/paper broker).

Conventions
- Bars are MID prices. bid = mid - spread/2, ask = mid + spread/2.
- Market orders fill at the NEXT bar's open (the caller guarantees this) plus half spread
  and adverse slippage.
- Long positions exit on the bid, shorts on the ask.
- If stop-loss and take-profit are both touched inside one bar, the STOP is assumed first
  (pessimistic; intrabar path is unknown on OHLC data).
- Gaps through a stop fill at the (worse) open price.
"""
from __future__ import annotations

from dataclasses import dataclass

from .costs import CostModel
from .instruments import Instrument
from .models import Position, Quote, Side


@dataclass(frozen=True)
class BarPx:
    open: float
    high: float
    low: float
    close: float
    spread_pips: float
    atr: float | None = None


@dataclass(frozen=True)
class ExitHit:
    price: float
    reason: str
    expected_price: float
    slippage_pips: float


class FillSimulator:
    def __init__(self, cost: CostModel) -> None:
        self.cost = cost

    def _slip(self, inst: Instrument, atr: float | None) -> float:
        extra = atr * self.cost.slippage_atr_fraction if (atr is not None and atr == atr) else 0.0  # NaN-safe
        return inst.from_pips(self.cost.slippage_pips) + extra

    def market_fill_price(self, inst: Instrument, side: Side, mid: float, spread_pips: float, atr: float | None = None) -> tuple[float, float]:
        """Returns (fill price, expected price at touch). Expected = bid/ask without slippage."""
        half = inst.from_pips(spread_pips) / 2
        touch = mid + half if side is Side.BUY else mid - half
        slip = self._slip(inst, atr)
        px = touch + slip if side is Side.BUY else touch - slip
        return inst.round_price(px), touch

    def check_exit_bar(self, inst: Instrument, pos: Position, bar: BarPx) -> ExitHit | None:
        half = inst.from_pips(bar.spread_pips) / 2
        slip = self._slip(inst, bar.atr)
        if pos.units > 0:  # long exits on bid
            o, h, l = bar.open - half, bar.high - half, bar.low - half
            sl, tp = pos.stop_loss, pos.take_profit
            if sl is not None and o <= sl:
                return ExitHit(inst.round_price(o - slip), "stop_loss_gap", sl, inst.to_pips(sl - (o - slip)))
            if tp is not None and o >= tp:
                return ExitHit(inst.round_price(o), "take_profit_gap", tp, 0.0)
            if sl is not None and l <= sl:
                return ExitHit(inst.round_price(sl - slip), self._stop_reason(pos), sl, inst.to_pips(slip))
            if tp is not None and h >= tp:
                return ExitHit(inst.round_price(tp), "take_profit", tp, 0.0)
        else:  # short exits on ask
            o, h, l = bar.open + half, bar.high + half, bar.low + half
            sl, tp = pos.stop_loss, pos.take_profit
            if sl is not None and o >= sl:
                return ExitHit(inst.round_price(o + slip), "stop_loss_gap", sl, inst.to_pips((o + slip) - sl))
            if tp is not None and o <= tp:
                return ExitHit(inst.round_price(o), "take_profit_gap", tp, 0.0)
            if sl is not None and h >= sl:
                return ExitHit(inst.round_price(sl + slip), self._stop_reason(pos), sl, inst.to_pips(slip))
            if tp is not None and l <= tp:
                return ExitHit(inst.round_price(tp), "take_profit", tp, 0.0)
        return None

    def check_exit_quote(self, inst: Instrument, pos: Position, q: Quote) -> ExitHit | None:
        slip = self._slip(inst, None)
        if pos.units > 0:
            if pos.stop_loss is not None and q.bid <= pos.stop_loss:
                return ExitHit(inst.round_price(q.bid - slip), self._stop_reason(pos), pos.stop_loss, inst.to_pips(pos.stop_loss - q.bid + slip))
            if pos.take_profit is not None and q.bid >= pos.take_profit:
                return ExitHit(inst.round_price(q.bid), "take_profit", pos.take_profit, 0.0)
        else:
            if pos.stop_loss is not None and q.ask >= pos.stop_loss:
                return ExitHit(inst.round_price(q.ask + slip), self._stop_reason(pos), pos.stop_loss, inst.to_pips(q.ask + slip - pos.stop_loss))
            if pos.take_profit is not None and q.ask <= pos.take_profit:
                return ExitHit(inst.round_price(q.ask), "take_profit", pos.take_profit, 0.0)
        return None

    @staticmethod
    def _stop_reason(pos: Position) -> str:
        return "trailing_stop" if pos.trailing_stop_pips else "stop_loss"

    @staticmethod
    def trail(inst: Instrument, pos: Position, favourable_price: float) -> float | None:
        """New trailing stop after a bar/quote (only ever tightens). Applied AFTER exit checks."""
        if not pos.trailing_stop_pips:
            return pos.stop_loss
        dist = inst.from_pips(pos.trailing_stop_pips)
        if pos.units > 0:
            cand = favourable_price - dist
            return inst.round_price(max(pos.stop_loss or -1e18, cand))
        cand = favourable_price + dist
        return inst.round_price(min(pos.stop_loss or 1e18, cand))
