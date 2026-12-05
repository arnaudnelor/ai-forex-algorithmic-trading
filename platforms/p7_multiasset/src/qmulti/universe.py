"""Configurable instrument universe (config/universe.json, shared with the Vercel API)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_UNIVERSE = ROOT / "config" / "universe.json"
CLASS_LABELS = {"forex": "Forex", "stock": "Stocks", "index": "Indices", "commodity": "Commodities", "futures": "Futures", "crypto": "Crypto"}


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    asset_class: str
    yahoo: str
    subclass: str | None = None
    sector: str | None = None
    stooq: str | None = None
    binance: str | None = None
    cost_bps: float = 5.0
    trading_hours: str | None = None
    benchmark: str | None = None
    currency: str = "USD"
    futures_root: str | None = None
    note: str | None = None
    optional: bool = False
    extra: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    @property
    def group(self) -> str:
        """Ranking category (brief: Forex, Stocks, Indices, Commodities, Futures, Crypto)."""
        return CLASS_LABELS[self.asset_class]

    @property
    def trades_24h(self) -> bool:
        return self.asset_class in ("forex", "crypto", "futures", "commodity")


def load_universe(path: str | Path = DEFAULT_UNIVERSE, classes: set[str] | None = None, extra_ids: list[str] | None = None) -> list[Asset]:
    raw = json.loads(Path(path).read_text())
    enabled = {k for k, v in raw.get("classes", {}).items() if v.get("enabled", True)}
    known = {f.name for f in Asset.__dataclass_fields__.values()} - {"extra"}
    out = []
    for item in raw["instruments"]:
        if item["asset_class"] not in enabled or (classes and item["asset_class"] not in classes):
            continue
        out.append(Asset(**{k: v for k, v in item.items() if k in known}, extra={k: v for k, v in item.items() if k not in known}))
    for t in extra_ids or []:  # dynamic expansion: any Yahoo ticker can be added at scan time
        if t not in {a.yahoo for a in out}:
            out.append(Asset(id=t.replace("^", "IDX_").replace("=", "_").replace(".", "_"), name=t, asset_class="stock", yahoo=t, sector="Watchlist"))
    ids = [a.id for a in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate instrument ids in universe")
    return out
