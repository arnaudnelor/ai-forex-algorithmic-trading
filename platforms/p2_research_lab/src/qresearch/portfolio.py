"""Portfolio construction: mean-variance, minimum variance, risk parity (ERC), volatility
targeting, correlation-clustered diversification, and dynamic allocation across strategies."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import optimize
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform


def shrink_cov(returns: pd.DataFrame, delta: float | None = None) -> pd.DataFrame:
    """Ledoit-Wolf shrinkage toward the scaled identity (via scikit-learn)."""
    from sklearn.covariance import LedoitWolf

    lw = LedoitWolf().fit(returns.dropna().to_numpy())
    return pd.DataFrame(lw.covariance_, index=returns.columns, columns=returns.columns)


def min_variance(cov: pd.DataFrame, long_only: bool = True) -> pd.Series:
    n = len(cov)
    bounds = [(0, 1)] * n if long_only else [(-1, 1)] * n
    res = optimize.minimize(lambda w: w @ cov.values @ w, np.full(n, 1 / n), bounds=bounds,
                            constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}], method="SLSQP")
    return pd.Series(res.x, index=cov.index)


def mean_variance(mu: pd.Series, cov: pd.DataFrame, risk_aversion: float = 5.0, long_only: bool = True, max_weight: float = 0.5) -> pd.Series:
    """max w'mu - (lambda/2) w'Cov w, sum w = 1. Expected returns are the weakest input: use
    shrunk/conservative estimates and prefer risk-based methods unless mu is credible."""
    n = len(mu)
    lo = 0 if long_only else -max_weight
    res = optimize.minimize(lambda w: -(w @ mu.values - risk_aversion / 2 * w @ cov.values @ w), np.full(n, 1 / n),
                            bounds=[(lo, max_weight)] * n, constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}], method="SLSQP")
    return pd.Series(res.x, index=mu.index)


def risk_parity(cov: pd.DataFrame) -> pd.Series:
    """Equal risk contribution (Maillard, Roncalli, Teiletche 2010)."""
    n = len(cov)
    C = cov.values

    def obj(w):
        port = w @ C @ w
        rc = w * (C @ w) / port
        return ((rc - 1 / n) ** 2).sum()

    res = optimize.minimize(obj, np.full(n, 1 / n), bounds=[(1e-6, 1)] * n,
                            constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}], method="SLSQP", options={"ftol": 1e-12})
    return pd.Series(res.x, index=cov.index)


def risk_contributions(w: pd.Series, cov: pd.DataFrame) -> pd.Series:
    port = w @ cov @ w
    return w * (cov @ w) / port


def vol_target_leverage(returns: pd.Series, target_vol: float, periods_per_year: float, lookback: int = 60, cap: float = 3.0) -> pd.Series:
    rv = returns.rolling(lookback).std() * np.sqrt(periods_per_year)
    return (target_vol / rv).shift(1).clip(upper=cap).fillna(0.0)  # shift: use yesterday's estimate


def correlation_clusters(returns: pd.DataFrame, threshold: float = 0.5) -> dict[str, int]:
    """Hierarchical clustering on correlation distance; assets in one cluster share risk."""
    corr = returns.corr().fillna(0)
    dist = np.sqrt(0.5 * (1 - corr.clip(-1, 1))).to_numpy(copy=True)  # copy: pandas CoW arrays are read-only
    np.fill_diagonal(dist, 0)
    Z = linkage(squareform(dist, checks=False), "average")
    labels = fcluster(Z, t=np.sqrt(0.5 * (1 - threshold)), criterion="distance")
    return dict(zip(corr.columns, map(int, labels)))


def dynamic_allocation(strategy_returns: pd.DataFrame, lookback: int = 120, rebalance: int = 20, method: str = "risk_parity") -> pd.DataFrame:
    """Walk-forward allocation across strategies using only trailing data."""
    w = pd.DataFrame(np.nan, index=strategy_returns.index, columns=strategy_returns.columns)
    for i in range(lookback, len(strategy_returns), rebalance):
        hist = strategy_returns.iloc[i - lookback : i]
        cov = hist.cov()
        if method == "risk_parity":
            wi = risk_parity(cov)
        elif method == "min_variance":
            wi = min_variance(cov)
        else:
            wi = pd.Series(1 / len(cov), index=cov.index)
        w.iloc[i] = wi.values
    return w.ffill().fillna(0.0)
