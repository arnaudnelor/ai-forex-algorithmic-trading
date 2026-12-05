"""Broker interface. Every broker (simulated, paper, OANDA, IBKR) implements this, so the
order manager and the rest of the ecosystem are broker-agnostic."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

from qcore.models import ClosedTrade, Fill, Order, Position, Quote

FillListener = Callable[[Fill, ClosedTrade | None], None]


class BrokerError(RuntimeError):
    pass


class Broker(ABC):
    name = "base"
    supports_server_side_stops = False

    def __init__(self) -> None:
        self.fill_listeners: list[FillListener] = []

    def on_fill(self, cb: FillListener) -> None:
        self.fill_listeners.append(cb)

    def _emit(self, f: Fill, t: ClosedTrade | None) -> None:
        for cb in self.fill_listeners:
            cb(f, t)

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    async def submit(self, order: Order) -> str:
        """Returns broker order id. Must include stop-loss / take-profit when given."""

    @abstractmethod
    async def cancel(self, order_id: str) -> bool: ...

    @abstractmethod
    async def modify_protection(self, symbol: str, strategy_id: str, stop_loss: float | None, take_profit: float | None) -> bool: ...

    @abstractmethod
    async def close_position(self, symbol: str, strategy_id: str, reason: str = "manual") -> Fill | None: ...

    @abstractmethod
    async def positions(self) -> list[Position]: ...

    @abstractmethod
    async def open_orders(self) -> list[Order]: ...

    @abstractmethod
    async def account(self) -> dict:
        """{'balance', 'equity', 'currency', ...}"""

    async def on_quote(self, q: Quote) -> None:  # brokers with local simulation override this
        return None
