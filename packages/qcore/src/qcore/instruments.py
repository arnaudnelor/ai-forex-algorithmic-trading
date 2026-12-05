"""Instrument registry.

Adding a pair = adding one entry (in code or in config/instruments.yaml).

`assumed_spread_pips` values are ASSUMPTIONS used only when the data source does not
provide bid/ask (e.g. Yahoo daily OHLC). They approximate typical retail all-in spreads
during liquid hours and must be replaced by measured spreads (P1 SpreadMonitor /
Dukascopy ticks / broker quotes) before trusting any cost-sensitive result.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Instrument:
    symbol: str  # canonical, e.g. "EURUSD"
    base: str
    quote: str
    pip_size: float
    price_precision: int
    assumed_spread_pips: float
    min_units: int = 1
    asset_class: str = "FX"
    aliases: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_jpy(self) -> bool:
        return self.quote == "JPY"

    def to_pips(self, price_diff: float) -> float:
        return price_diff / self.pip_size

    def from_pips(self, pips: float) -> float:
        return pips * self.pip_size

    def round_price(self, price: float) -> float:
        return round(price, self.price_precision)

    # Broker / vendor symbol conventions
    @property
    def oanda(self) -> str:
        return f"{self.base}_{self.quote}"

    @property
    def ibkr(self) -> str:
        return f"{self.base}.{self.quote}"

    @property
    def yahoo(self) -> str:
        return f"{self.base}{self.quote}=X"


def _fx(sym: str, spread: float) -> Instrument:
    base, quote = sym[:3], sym[3:]
    jpy = quote == "JPY"
    return Instrument(
        symbol=sym,
        base=base,
        quote=quote,
        pip_size=0.01 if jpy else 0.0001,
        price_precision=3 if jpy else 5,
        assumed_spread_pips=spread,
    )


# Initial universe requested in the brief + the extra majors present in the user's data.
_DEFAULTS: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        _fx("EURUSD", 1.0),
        _fx("GBPUSD", 1.4),
        _fx("USDJPY", 1.2),
        _fx("GBPJPY", 2.8),
        _fx("AUDUSD", 1.3),
        _fx("USDCAD", 1.7),
        _fx("EURJPY", 2.0),
        _fx("NZDUSD", 1.9),
        _fx("USDCHF", 1.7),
    ]
}

CORE_UNIVERSE: tuple[str, ...] = ("EURUSD", "GBPUSD", "USDJPY", "GBPJPY", "AUDUSD", "USDCAD", "EURJPY")


class InstrumentRegistry:
    def __init__(self, instruments: dict[str, Instrument] | None = None) -> None:
        self._by_symbol: dict[str, Instrument] = dict(instruments or _DEFAULTS)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "InstrumentRegistry":
        reg = cls()
        p = Path(path)
        if p.exists():
            raw = yaml.safe_load(p.read_text()) or {}
            for sym, spec in (raw.get("instruments") or {}).items():
                sym = normalize_symbol(sym)
                base_inst = _fx(sym, float(spec.get("assumed_spread_pips", 2.0)))
                reg.add(
                    Instrument(
                        symbol=sym,
                        base=spec.get("base", base_inst.base),
                        quote=spec.get("quote", base_inst.quote),
                        pip_size=float(spec.get("pip_size", base_inst.pip_size)),
                        price_precision=int(spec.get("price_precision", base_inst.price_precision)),
                        assumed_spread_pips=float(spec.get("assumed_spread_pips", base_inst.assumed_spread_pips)),
                        min_units=int(spec.get("min_units", 1)),
                    )
                )
        return reg

    def add(self, inst: Instrument) -> None:
        self._by_symbol[inst.symbol] = inst

    def get(self, symbol: str) -> Instrument:
        sym = normalize_symbol(symbol)
        if sym not in self._by_symbol:
            if len(sym) == 6 and sym.isalpha():
                inst = _fx(sym, 2.5)
                self._by_symbol[sym] = inst
                return inst
            raise KeyError(f"Unknown instrument: {symbol}")
        return self._by_symbol[sym]

    def __contains__(self, symbol: str) -> bool:
        return normalize_symbol(symbol) in self._by_symbol

    def symbols(self) -> list[str]:
        return sorted(self._by_symbol)

    def currencies(self) -> list[str]:
        out: set[str] = set()
        for i in self._by_symbol.values():
            out.update((i.base, i.quote))
        return sorted(out)


def normalize_symbol(symbol: str) -> str:
    """'EUR/USD', 'EUR_USD', 'EUR.USD', 'EURUSD=X', 'eurusd' -> 'EURUSD'."""
    s = symbol.upper().replace("=X", "")
    for ch in "/_.- ":
        s = s.replace(ch, "")
    return s


REGISTRY = InstrumentRegistry()
