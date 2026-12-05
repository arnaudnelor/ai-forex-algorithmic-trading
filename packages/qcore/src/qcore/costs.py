"""Transaction cost model shared by backtesting (P2), simulation broker (P4) and risk (P5).

All-in cost of a round trip = spread + slippage (both legs) + commission.
Spread comes, in order of preference, from: measured bid/ask in the data -> the bar's
`spread` column -> the instrument's ASSUMED spread (flagged in reports).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from .fx import conversion_rate, notional_account
from .instruments import Instrument

SESSION_SPREAD_MULTIPLIER = {
    "LONDON_NY_OVERLAP": 1.0,
    "LONDON": 1.0,
    "NEW_YORK": 1.1,
    "TOKYO_LONDON_OVERLAP": 1.1,
    "ASIA": 1.4,
    "OFF_HOURS": 2.0,
    "CLOSED": 3.0,
}


@dataclass
class CostModel:
    account_ccy: str = "USD"
    slippage_pips: float = 0.2  # per fill, adverse
    slippage_atr_fraction: float = 0.0  # extra adverse slippage as fraction of bar ATR (stops in fast markets)
    commission_per_million: float = 0.0  # account ccy per 1M account-ccy notional, per side
    min_commission: float = 0.0  # per order
    spread_override_pips: dict[str, float] = field(default_factory=dict)
    spread_multiplier: float = 1.0  # stress lever (x2, x3 in robustness tests)
    use_session_multiplier: bool = False

    def spread_pips(self, inst: Instrument, measured_spread_price: float | None = None, session: str | None = None) -> float:
        if measured_spread_price is not None and measured_spread_price == measured_spread_price and measured_spread_price > 0:
            base = inst.to_pips(measured_spread_price)
        else:
            base = self.spread_override_pips.get(inst.symbol, inst.assumed_spread_pips)
            if self.use_session_multiplier and session:
                base *= SESSION_SPREAD_MULTIPLIER.get(session, 1.0)
        return base * self.spread_multiplier

    def commission(self, inst: Instrument, units: float, price: float, mids: Mapping[str, float]) -> float:
        if self.commission_per_million <= 0 and self.min_commission <= 0:
            return 0.0
        notional = notional_account(inst, units, price, self.account_ccy, mids)
        return max(self.min_commission, notional / 1e6 * self.commission_per_million)

    def half_spread_cost(self, inst: Instrument, units: float, spread_pips: float, mids: Mapping[str, float]) -> float:
        return abs(units) * inst.from_pips(spread_pips) / 2 * conversion_rate(inst.quote, self.account_ccy, mids)

    @classmethod
    def ibkr_idealpro(cls, account_ccy: str = "USD") -> "CostModel":
        """Commission 0.2 bp of trade value (lowest-volume tier) with USD 2 minimum per order,
        per IBKR's published IdealPro schedule. Spreads are NOT included - use measured quotes."""
        return cls(account_ccy=account_ccy, commission_per_million=20.0, min_commission=2.0, slippage_pips=0.1)

    @classmethod
    def retail_spread_only(cls, account_ccy: str = "USD") -> "CostModel":
        return cls(account_ccy=account_ccy, commission_per_million=0.0, slippage_pips=0.2)
