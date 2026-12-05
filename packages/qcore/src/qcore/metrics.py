"""Performance metrics (single implementation used by research, terminal and reports).

Conventions: equity in account currency; returns are simple per-bar returns of equity;
annualisation uses `periods_per_year` (see qcore.timeutil.BARS_PER_YEAR). Sharpe uses a
zero risk-free rate unless given. Trade statistics use NET P&L (after all costs).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .models import ClosedTrade


@dataclass
class PerformanceReport:
    start: str | None
    end: str | None
    periods: int
    total_return: float
    cagr: float | None
    annual_volatility: float
    sharpe: float
    sortino: float
    max_drawdown: float
    max_drawdown_duration_bars: int
    calmar: float | None
    n_trades: int
    win_rate: float | None
    profit_factor: float | None
    expectancy: float | None
    expectancy_r: float | None
    avg_win: float | None
    avg_loss: float | None
    largest_loss: float | None
    total_costs: float
    turnover: float | None
    exposure: float | None

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in d.items()}


def returns_from_equity(equity: pd.Series) -> pd.Series:
    return equity.pct_change().fillna(0.0)


def sharpe_ratio(returns: pd.Series | np.ndarray, periods_per_year: float, rf: float = 0.0) -> float:
    r = np.asarray(returns, dtype=float) - rf / periods_per_year
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * math.sqrt(periods_per_year)) if sd > 0 else 0.0


def sortino_ratio(returns: pd.Series | np.ndarray, periods_per_year: float) -> float:
    r = np.asarray(returns, dtype=float)
    downside = np.minimum(r, 0.0)
    dd = math.sqrt((downside**2).mean()) if len(r) else 0.0
    return float(r.mean() / dd * math.sqrt(periods_per_year)) if dd > 0 else 0.0


def drawdown_series(equity: pd.Series) -> pd.Series:
    peak = equity.cummax()
    return equity / peak - 1.0


def max_drawdown(equity: pd.Series) -> tuple[float, int]:
    dd = drawdown_series(equity)
    mdd = float(dd.min()) if len(dd) else 0.0
    # longest underwater stretch in bars
    under = (dd < 0).astype(int).to_numpy()
    longest = cur = 0
    for u in under:
        cur = cur + 1 if u else 0
        longest = max(longest, cur)
    return mdd, longest


def trade_stats(trades: Sequence[ClosedTrade]) -> dict:
    if not trades:
        return dict(n_trades=0, win_rate=None, profit_factor=None, expectancy=None, expectancy_r=None,
                    avg_win=None, avg_loss=None, largest_loss=None, total_costs=0.0)
    pnl = np.array([t.net_pnl for t in trades])
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    gross_win, gross_loss = wins.sum(), -losses.sum()
    rs = [t.r_multiple for t in trades if t.r_multiple is not None]
    return dict(
        n_trades=len(pnl),
        win_rate=float(len(wins) / len(pnl)),
        profit_factor=float(gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else None),
        expectancy=float(pnl.mean()),
        expectancy_r=float(np.mean(rs)) if rs else None,
        avg_win=float(wins.mean()) if len(wins) else None,
        avg_loss=float(losses.mean()) if len(losses) else None,
        largest_loss=float(pnl.min()),
        total_costs=float(sum(t.costs for t in trades)),
    )


def performance_report(
    equity: pd.Series,
    periods_per_year: float,
    trades: Sequence[ClosedTrade] = (),
    total_costs: float | None = None,
    traded_notional: float | None = None,
    exposure: float | None = None,
) -> PerformanceReport:
    equity = equity.dropna()
    rets = returns_from_equity(equity)
    n = len(equity)
    total_ret = float(equity.iloc[-1] / equity.iloc[0] - 1) if n > 1 else 0.0
    years = n / periods_per_year if periods_per_year else 0
    cagr = float((1 + total_ret) ** (1 / years) - 1) if years >= 0.5 and total_ret > -1 else None
    vol = float(rets.std(ddof=1) * math.sqrt(periods_per_year)) if n > 2 else 0.0
    mdd, mdd_dur = max_drawdown(equity)
    ts = trade_stats(trades)
    if total_costs is not None:
        ts["total_costs"] = float(total_costs)
    turnover = None
    if traded_notional is not None and n > 1 and years > 0:
        turnover = float(traded_notional / equity.mean() / years)
    idx = equity.index
    return PerformanceReport(
        start=str(idx[0]) if n else None,
        end=str(idx[-1]) if n else None,
        periods=n,
        total_return=total_ret,
        cagr=cagr,
        annual_volatility=vol,
        sharpe=sharpe_ratio(rets.iloc[1:], periods_per_year),
        sortino=sortino_ratio(rets.iloc[1:], periods_per_year),
        max_drawdown=mdd,
        max_drawdown_duration_bars=mdd_dur,
        calmar=float(cagr / abs(mdd)) if cagr is not None and mdd < 0 else None,
        turnover=turnover,
        exposure=exposure,
        **ts,
    )


# ------------------------------------------------------------------ overfitting-aware stats
def probabilistic_sharpe_ratio(returns: np.ndarray, sr_benchmark: float = 0.0) -> float:
    """PSR (Bailey & Lopez de Prado 2012), per-period Sharpe, adjusts for skew/kurtosis."""
    r = np.asarray(returns, dtype=float)
    n = len(r)
    if n < 10 or r.std(ddof=1) == 0:
        return float("nan")
    sr = r.mean() / r.std(ddof=1)
    skew = stats.skew(r)
    kurt = stats.kurtosis(r, fisher=False)
    denom = math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr**2))
    return float(stats.norm.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / denom))


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """Expected maximum of N independent per-period Sharpe estimates under H0 (SR=0)."""
    if n_trials <= 1:
        return 0.0
    g = 0.5772156649
    z1 = stats.norm.ppf(1 - 1 / n_trials)
    z2 = stats.norm.ppf(1 - 1 / (n_trials * math.e))
    return float(math.sqrt(sr_variance) * ((1 - g) * z1 + g * z2))


def deflated_sharpe_ratio(returns: np.ndarray, n_trials: int, trial_sharpes: Sequence[float] | None = None) -> float:
    """DSR (Bailey & Lopez de Prado 2014): PSR against the Sharpe expected from luck alone
    given how many configurations were tried. Returns a probability in [0, 1]."""
    if trial_sharpes is not None and len(trial_sharpes) > 1:
        var = float(np.var(trial_sharpes, ddof=1))
    else:
        r = np.asarray(returns, dtype=float)
        var = 1.0 / max(len(r) - 1, 1)  # variance of SR estimator under H0
    sr0 = expected_max_sharpe(n_trials, var)
    return probabilistic_sharpe_ratio(returns, sr0)


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))
