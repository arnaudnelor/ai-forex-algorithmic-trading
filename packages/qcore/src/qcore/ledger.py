"""Account ledger: positions, realised/unrealised P&L in account currency, closed trades.

Netting model: one net position per (symbol, strategy). Opposite fills reduce/close/flip.
Used by the event-driven backtester (P2) and the simulated/paper broker (P4) so that a
strategy produces identical accounting in research and in simulation.

Cost accounting
- Spread and slippage are embedded in fill prices (fills happen at bid/ask +/- slippage),
  so they are already inside `gross_pnl`. `spread_cost` on a Fill is informational.
- Commission is charged in cash at each fill.
- ClosedTrade.net_pnl = gross_pnl - entry commission share - exit commission.
- ClosedTrade.costs = spread cost (both legs) + commissions (both legs), informational.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from .costs import CostModel
from .fx import conversion_rate
from .instruments import REGISTRY, InstrumentRegistry
from .models import ClosedTrade, Fill, Position, Side


@dataclass
class _EntryCosts:
    commission: float = 0.0
    spread: float = 0.0


class Ledger:
    def __init__(self, initial_balance: float, account_ccy: str = "USD", registry: InstrumentRegistry = REGISTRY) -> None:
        self.account_ccy = account_ccy
        self.registry = registry
        self.initial_balance = initial_balance
        self.balance = initial_balance  # realised cash
        self.positions: dict[tuple[str, str], Position] = {}
        self.closed: list[ClosedTrade] = []
        self.fills: list[Fill] = []
        self.total_commission = 0.0
        self.total_spread_cost = 0.0
        self.traded_notional = 0.0
        self._entry: dict[tuple[str, str], _EntryCosts] = {}

    # ------------------------------------------------------------------ queries
    def equity(self, mids: Mapping[str, float]) -> float:
        return self.balance + sum(self.unrealized(p, mids) for p in self.positions.values())

    def unrealized(self, pos: Position, mids: Mapping[str, float]) -> float:
        inst = self.registry.get(pos.symbol)
        mid = mids.get(pos.symbol)
        if mid is None:
            return pos.unrealized_pnl
        pos.unrealized_pnl = pos.units * (mid - pos.avg_price) * conversion_rate(inst.quote, self.account_ccy, mids)
        return pos.unrealized_pnl

    def open_positions(self) -> list[Position]:
        return list(self.positions.values())

    def position(self, symbol: str, strategy_id: str) -> Position | None:
        return self.positions.get((symbol, strategy_id))

    # ------------------------------------------------------------------ mutations
    def apply_fill(
        self,
        fill: Fill,
        strategy_id: str,
        mids: Mapping[str, float],
        cost: CostModel,
        spread_pips: float,
        stop_loss: float | None = None,
        take_profit: float | None = None,
        trailing_stop_pips: float | None = None,
        initial_risk: float | None = None,
    ) -> ClosedTrade | None:
        inst = self.registry.get(fill.symbol)
        fx = conversion_rate(inst.quote, self.account_ccy, mids)
        commission = cost.commission(inst, fill.units, fill.price, mids)
        spread_cost = abs(fill.units) * inst.from_pips(spread_pips) / 2 * fx
        fill.commission, fill.spread_cost, fill.strategy_id = commission, spread_cost, strategy_id
        self.fills.append(fill)
        self.total_commission += commission
        self.total_spread_cost += spread_cost
        self.traded_notional += abs(fill.units) * fill.price * fx
        self.balance -= commission

        key = (fill.symbol, strategy_id)
        signed = fill.units * fill.side.sign
        pos = self.positions.get(key)

        def _open(units: float, comm: float, spr: float) -> None:
            self.positions[key] = Position(
                symbol=fill.symbol, strategy_id=strategy_id, units=units, avg_price=fill.price,
                stop_loss=stop_loss, take_profit=take_profit, trailing_stop_pips=trailing_stop_pips,
                opened_at=fill.ts, entry_order_id=fill.order_id, initial_risk=initial_risk,
            )
            self._entry[key] = _EntryCosts(comm, spr)

        if pos is None:
            _open(signed, commission, spread_cost)
            return None

        if (pos.units > 0) == (signed > 0):  # scale in
            new_units = pos.units + signed
            pos.avg_price = (pos.avg_price * pos.units + fill.price * signed) / new_units
            pos.units = new_units
            ec = self._entry.setdefault(key, _EntryCosts())
            ec.commission += commission
            ec.spread += spread_cost
            return None

        # ---- reduce / close / flip
        closing = min(abs(signed), abs(pos.units))
        frac_pos = closing / abs(pos.units)
        frac_fill = closing / abs(signed)
        direction = 1 if pos.units > 0 else -1
        gross = closing * direction * (fill.price - pos.avg_price) * fx
        self.balance += gross
        ec = self._entry.setdefault(key, _EntryCosts())
        entry_comm, entry_spr = ec.commission * frac_pos, ec.spread * frac_pos
        exit_comm, exit_spr = commission * frac_fill, spread_cost * frac_fill
        net = gross - entry_comm - exit_comm
        r_mult = None
        if pos.initial_risk:
            r_mult = net / (pos.initial_risk * frac_pos)
        trade = ClosedTrade(
            symbol=fill.symbol, strategy_id=strategy_id, side=Side.BUY if direction > 0 else Side.SELL,
            units=closing, entry_price=pos.avg_price, exit_price=fill.price, opened_at=pos.opened_at,
            closed_at=fill.ts, exit_reason=fill.reason, gross_pnl=gross,
            costs=entry_comm + entry_spr + exit_comm + exit_spr, net_pnl=net, r_multiple=r_mult,
        )
        self.closed.append(trade)

        remaining = pos.units + signed
        if abs(remaining) < 1e-9:
            del self.positions[key]
            self._entry.pop(key, None)
        elif (remaining > 0) == (pos.units > 0):  # partial close
            pos.units = remaining
            ec.commission -= entry_comm
            ec.spread -= entry_spr
            if pos.initial_risk:
                pos.initial_risk *= 1 - frac_pos
        else:  # flip: remainder of the fill opens a new position
            del self.positions[key]
            _open(remaining, commission - exit_comm, spread_cost - exit_spr)
        return trade

    def update_protection(self, symbol: str, strategy_id: str, stop_loss: float | None = None, take_profit: float | None = None) -> None:
        pos = self.positions.get((symbol, strategy_id))
        if pos is None:
            raise KeyError(f"no position {symbol}/{strategy_id}")
        if stop_loss is not None:
            pos.stop_loss = stop_loss
        if take_profit is not None:
            pos.take_profit = take_profit

    def snapshot(self, ts: datetime, mids: Mapping[str, float]) -> dict:
        return {"ts": ts, "balance": self.balance, "equity": self.equity(mids), "open_positions": len(self.positions)}
