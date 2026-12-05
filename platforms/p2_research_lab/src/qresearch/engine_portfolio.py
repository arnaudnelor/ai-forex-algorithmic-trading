"""Target-weight portfolio backtester (fast; used for optimisation, WFA, PBO).

Timing (no look-ahead):
  - Strategy computes target weights w[t] from data up to the CLOSE of bar t.
  - Rebalance happens at the OPEN of bar t+1 at bid/ask (+slippage).
  - P&L over bar t+1 = old units x (open - prev close) + new units x (close - open).
Weights are notional exposure / equity in account currency (1.0 = 1x leverage on that pair;
negative = short base currency). Costs: half-spread + slippage per side + commission.

Trades are derived afterwards from the holdings matrix: a trade is a maximal run of bars
with a same-signed position in one symbol (scaling in/out stays inside the trade).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from qcore.costs import CostModel
from qcore.fx import conversion_rate
from qcore.instruments import REGISTRY
from qcore.metrics import PerformanceReport, performance_report
from qcore.models import ClosedTrade, Side
from qcore.timeutil import BARS_PER_YEAR


@dataclass
class PortfolioResult:
    equity: pd.Series
    weights: pd.DataFrame
    units: pd.DataFrame
    pnl: pd.DataFrame  # gross P&L per bar per symbol (account ccy)
    costs: pd.DataFrame  # costs per bar per symbol (account ccy)
    trades: list[ClosedTrade]
    timeframe: str
    traded_notional: float
    assumed_spread: bool
    report: PerformanceReport = field(init=False)

    def __post_init__(self) -> None:
        exposure = float((self.units.abs().sum(axis=1) > 0).mean()) if len(self.units) else 0.0
        self.report = performance_report(self.equity, BARS_PER_YEAR[self.timeframe], self.trades,
                                         float(self.costs.to_numpy().sum()), self.traded_notional, exposure)

    @property
    def returns(self) -> pd.Series:
        return self.equity.pct_change().fillna(0.0)


def align_panel(data: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Common index; forward-fill prices across holes but mark them non-tradable."""
    idx = pd.DatetimeIndex(sorted(set().union(*[set(df.index) for df in data.values()])))
    out = {}
    for s, df in data.items():
        d = df.reindex(idx)
        d["tradable"] = d["close"].notna()
        d[["open", "high", "low", "close"]] = d[["open", "high", "low", "close"]].ffill()
        out[s] = d
    return out


def _fx_matrix(insts, conv: dict[str, np.ndarray], n: int, account_ccy: str) -> np.ndarray:
    fx = np.full((n, len(insts)), np.nan)
    for i in range(n):
        mids = {s: float(v[i]) for s, v in conv.items() if v[i] == v[i]}
        for j, inst in enumerate(insts):
            try:
                fx[i, j] = conversion_rate(inst.quote, account_ccy, mids)
            except Exception:
                fx[i, j] = fx[i - 1, j] if i else np.nan
    return fx


def run_portfolio(
    data: dict[str, pd.DataFrame],
    weights: pd.DataFrame,
    timeframe: str,
    cost: CostModel,
    initial_equity: float = 100_000.0,
    rebalance_threshold: float = 0.10,
    fx_mids: dict[str, pd.Series] | None = None,
    strategy_id: str = "portfolio",
    execution_delay: int = 0,
) -> PortfolioResult:
    panel = align_panel({s: data[s] for s in weights.columns})
    syms = list(weights.columns)
    idx = panel[syms[0]].index
    w = weights.reindex(idx).fillna(0.0)
    if execution_delay:
        w = w.shift(execution_delay).fillna(0.0)  # robustness test: act N bars late
    w = w.to_numpy()
    n, k = w.shape
    o = np.column_stack([panel[s]["open"].to_numpy() for s in syms])
    c = np.column_stack([panel[s]["close"].to_numpy() for s in syms])
    tradable = np.column_stack([panel[s]["tradable"].to_numpy() for s in syms])
    spr = np.column_stack([panel[s]["spread"].to_numpy(dtype=float) if "spread" in panel[s] else np.full(n, np.nan) for s in syms])
    insts = [REGISTRY.get(s) for s in syms]
    conv = {s: panel[s]["close"].to_numpy() for s in syms}
    for s, ser in (fx_mids or {}).items():
        conv.setdefault(s, ser.reindex(idx).ffill().to_numpy())
    fx = _fx_matrix(insts, conv, n, cost.account_ccy)
    if np.isnan(fx).any():
        raise ValueError(f"missing FX conversion data into {cost.account_ccy}; pass fx_mids")

    spread_px = np.empty((n, k))
    for j, inst in enumerate(insts):
        for i in range(n):
            sp = spr[i, j]
            spread_px[i, j] = inst.from_pips(cost.spread_pips(inst, sp if sp == sp else None))
    slip_px = np.array([inst.from_pips(cost.slippage_pips) for inst in insts])

    units = np.zeros((n, k))
    gap = np.zeros((n, k))
    intra = np.zeros((n, k))
    cst = np.zeros((n, k))
    equity = np.empty(n)
    equity[0] = initial_equity
    cur = np.zeros(k)
    traded = 0.0
    use_comm = cost.commission_per_million > 0 or cost.min_commission > 0

    for i in range(1, n):
        eq_prev = equity[i - 1]
        gap[i] = cur * (o[i] - c[i - 1]) * fx[i - 1]
        new = cur.copy()
        for j in range(k):
            if not tradable[i, j] or o[i, j] <= 0:
                continue
            tgt = w[i - 1, j] * eq_prev / (o[i, j] * fx[i - 1, j])
            diff = tgt - cur[j]
            if diff == 0:
                continue
            flip_or_close = (tgt == 0) or (np.sign(tgt) != np.sign(cur[j]))
            if flip_or_close or abs(diff) > rebalance_threshold * abs(tgt):
                notional = abs(diff) * o[i, j] * fx[i - 1, j]
                comm = max(cost.min_commission, notional / 1e6 * cost.commission_per_million) if use_comm else 0.0
                cst[i, j] = abs(diff) * (spread_px[i, j] / 2 + slip_px[j]) * fx[i - 1, j] + comm
                traded += notional
                new[j] = tgt
        intra[i] = new * (c[i] - o[i]) * fx[i]
        cur = new
        units[i] = cur
        equity[i] = eq_prev + gap[i].sum() + intra[i].sum() - cst[i].sum()

    trades = _extract_trades(units, gap, intra, cst, o, idx, syms, strategy_id)
    return PortfolioResult(
        equity=pd.Series(equity, index=idx, name="equity"),
        weights=pd.DataFrame(w, index=idx, columns=syms),
        units=pd.DataFrame(units, index=idx, columns=syms),
        pnl=pd.DataFrame(gap + intra, index=idx, columns=syms),
        costs=pd.DataFrame(cst, index=idx, columns=syms),
        trades=trades,
        timeframe=timeframe,
        traded_notional=traded,
        assumed_spread=bool(np.isnan(spr).all()),
    )


def _extract_trades(units, gap, intra, cst, o, idx, syms, strategy_id) -> list[ClosedTrade]:
    out: list[ClosedTrade] = []
    n, k = units.shape
    for j in range(k):
        sgn = np.sign(units[:, j])
        i = 1
        while i < n:
            if sgn[i] == 0:
                i += 1
                continue
            s = i
            while i + 1 < n and sgn[i + 1] == sgn[s]:
                i += 1
            e = i
            if e + 1 >= n:  # still open at the end of the sample -> not a closed trade
                break
            gross = intra[s : e + 1, j].sum() + gap[s + 1 : e + 2, j].sum()
            exit_cost = cst[e + 1, j]
            if sgn[e + 1] != 0:  # flip: split exit/entry cost by size
                a, b = abs(units[e, j]), abs(units[e + 1, j])
                exit_cost *= a / (a + b)
            costs = cst[s : e + 1, j].sum() + exit_cost
            out.append(ClosedTrade(
                symbol=syms[j], strategy_id=strategy_id, side=Side.BUY if sgn[s] > 0 else Side.SELL,
                units=float(abs(units[s, j])), entry_price=float(o[s, j]), exit_price=float(o[e + 1, j]),
                opened_at=idx[s].to_pydatetime(), closed_at=idx[e + 1].to_pydatetime(), exit_reason="signal",
                gross_pnl=float(gross), costs=float(costs), net_pnl=float(gross - costs),
            ))
            i = e + 1
    out.sort(key=lambda t: t.closed_at)
    return out
