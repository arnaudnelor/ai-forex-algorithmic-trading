"""FX arithmetic: P&L in quote currency -> account currency, pip values, notional."""
from __future__ import annotations

from collections.abc import Mapping

from .instruments import REGISTRY, Instrument


class ConversionError(ValueError):
    pass


def conversion_rate(from_ccy: str, to_ccy: str, mids: Mapping[str, float]) -> float:
    """Rate to multiply an amount in `from_ccy` to obtain `to_ccy`.

    `mids` maps canonical symbols (e.g. 'USDJPY') to mid prices. Tries direct, inverse,
    then a USD bridge. Raises ConversionError rather than guessing.
    """
    if from_ccy == to_ccy:
        return 1.0
    direct, inverse = f"{from_ccy}{to_ccy}", f"{to_ccy}{from_ccy}"
    if direct in mids and mids[direct] > 0:
        return float(mids[direct])
    if inverse in mids and mids[inverse] > 0:
        return 1.0 / float(mids[inverse])
    if "USD" not in (from_ccy, to_ccy):
        return conversion_rate(from_ccy, "USD", mids) * conversion_rate("USD", to_ccy, mids)
    raise ConversionError(f"No rate to convert {from_ccy}->{to_ccy}; have {sorted(mids)}")


def pnl_quote_ccy(units: float, entry: float, exit_: float) -> float:
    """Signed units (+long/-short). Result in the pair's quote currency."""
    return units * (exit_ - entry)


def to_account(amount_quote: float, inst: Instrument, account_ccy: str, mids: Mapping[str, float]) -> float:
    return amount_quote * conversion_rate(inst.quote, account_ccy, mids)


def pip_value(inst: Instrument, units: float, account_ccy: str, mids: Mapping[str, float]) -> float:
    """Account-currency value of a 1-pip move for `units` of base currency."""
    return abs(units) * inst.pip_size * conversion_rate(inst.quote, account_ccy, mids)


def notional_account(inst: Instrument, units: float, price: float, account_ccy: str, mids: Mapping[str, float]) -> float:
    """Absolute notional in account currency (units of base * price in quote -> account)."""
    return abs(units) * price * conversion_rate(inst.quote, account_ccy, mids)


def units_for_risk(
    inst: Instrument,
    risk_amount_account: float,
    stop_distance_price: float,
    account_ccy: str,
    mids: Mapping[str, float],
) -> float:
    """Units such that hitting the stop loses `risk_amount_account` (before costs)."""
    if stop_distance_price <= 0:
        raise ValueError("stop distance must be positive")
    loss_per_unit = stop_distance_price * conversion_rate(inst.quote, account_ccy, mids)
    return risk_amount_account / loss_per_unit


def instrument(symbol: str) -> Instrument:
    return REGISTRY.get(symbol)
