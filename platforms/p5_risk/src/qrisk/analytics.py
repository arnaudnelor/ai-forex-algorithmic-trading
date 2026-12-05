"""Portfolio risk analytics: exposures, VaR/CVaR (historical, parametric, Monte Carlo),
historical stress tests, scenario shocks, risk contributions, volatility-target sizing."""
from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd
from scipy import stats

from qcore.fx import conversion_rate
from qcore.instruments import REGISTRY


def position_notionals(positions: list[dict], mids: Mapping[str, float], account_ccy: str) -> pd.Series:
    """Signed notional in account currency per symbol (+ long base currency)."""
    out: dict[str, float] = {}
    for p in positions:
        inst = REGISTRY.get(p["symbol"])
        px = mids[p["symbol"]]
        out[p["symbol"]] = out.get(p["symbol"], 0.0) + p["units"] * px * conversion_rate(inst.quote, account_ccy, mids)
    return pd.Series(out, dtype=float)


def currency_exposure(positions: list[dict], mids: Mapping[str, float], account_ccy: str) -> pd.Series:
    """Net exposure per currency in account currency: long EURUSD = +EUR, -USD."""
    exp: dict[str, float] = {}
    for sym, n in position_notionals(positions, mids, account_ccy).items():
        inst = REGISTRY.get(sym)
        exp[inst.base] = exp.get(inst.base, 0.0) + n
        exp[inst.quote] = exp.get(inst.quote, 0.0) - n
    return pd.Series(exp, dtype=float).sort_values(key=np.abs, ascending=False)


def portfolio_pnl_series(notionals: pd.Series, returns: pd.DataFrame) -> pd.Series:
    """Historical P&L of TODAY's positions under each past day's returns (simple returns of pairs)."""
    cols = [c for c in notionals.index if c in returns.columns]
    if not cols:
        return pd.Series(dtype=float)
    return returns[cols].fillna(0.0) @ notionals[cols]


def var_cvar(notionals: pd.Series, returns: pd.DataFrame, level: float = 0.99, method: str = "historical",
             n_sims: int = 20000, seed: int = 0) -> dict:
    """1-period VaR and CVaR (expected shortfall) as POSITIVE loss amounts in account currency."""
    cols = [c for c in notionals.index if c in returns.columns]
    if not cols or notionals[cols].abs().sum() == 0:
        return {"var": 0.0, "cvar": 0.0, "method": method, "level": level}
    R = returns[cols].dropna()
    w = notionals[cols].to_numpy()
    if method == "historical":
        pnl = R.to_numpy() @ w
    elif method == "parametric":
        mu, cov = R.mean().to_numpy(), R.cov().to_numpy()
        m, sd = float(w @ mu), float(np.sqrt(w @ cov @ w))
        z = stats.norm.ppf(1 - level)
        var = -(m + z * sd)
        cvar = -(m - sd * stats.norm.pdf(z) / (1 - level))
        return {"var": max(0.0, var), "cvar": max(0.0, cvar), "method": method, "level": level}
    elif method == "monte_carlo":
        rng = np.random.default_rng(seed)
        # Student-t (df=5) copula-free approximation to capture fat tails
        L = np.linalg.cholesky(R.cov().to_numpy() + 1e-12 * np.eye(len(cols)))
        t = rng.standard_t(5, size=(n_sims, len(cols))) / np.sqrt(5 / 3)
        sims = R.mean().to_numpy() + t @ L.T
        pnl = sims @ w
    else:
        raise ValueError(method)
    q = np.quantile(pnl, 1 - level)
    tail = pnl[pnl <= q]
    return {"var": float(max(0.0, -q)), "cvar": float(max(0.0, -tail.mean())) if len(tail) else float(max(0.0, -q)), "method": method, "level": level}


def historical_stress(notionals: pd.Series, returns: pd.DataFrame, windows: tuple[int, ...] = (1, 5, 20), top: int = 3) -> list[dict]:
    """Apply the worst historical k-day windows (by portfolio P&L) to current positions."""
    out = []
    for k in windows:
        roll = returns.rolling(k).apply(lambda x: np.prod(1 + x) - 1, raw=True) if k > 1 else returns
        pnl = portfolio_pnl_series(notionals, roll.dropna())
        for ts, v in pnl.nsmallest(top).items():
            out.append({"window_days": k, "end": str(ts.date()) if hasattr(ts, "date") else str(ts), "pnl": float(v)})
    return out


def scenario_shocks(positions: list[dict], mids: Mapping[str, float], account_ccy: str, scenarios: dict[str, dict[str, float]]) -> dict[str, float]:
    """scenarios: name -> {currency: % move vs USD}. E.g. {'USD +3%': {'USD': 3}}.
    A pair's move = (1+base move)/(1+quote move) - 1, with currencies expressed vs USD."""
    out = {}
    notion = position_notionals(positions, mids, account_ccy)
    for name, shock in scenarios.items():
        usd = shock.get("USD", 0.0) / 100

        def value_change(c: str) -> float:
            """% change of currency c's value measured in USD. A USD shock of +x% is modelled as every
            other currency moving by 1/(1+x) - 1 vs USD (USD itself is the numeraire: 0)."""
            if c == "USD":
                return 0.0
            own = shock.get(c, 0.0) / 100
            return (1 + own) / (1 + usd) - 1

        tot = 0.0
        for sym, n in notion.items():
            inst = REGISTRY.get(sym)
            pair_move = (1 + value_change(inst.base)) / (1 + value_change(inst.quote)) - 1
            tot += n * pair_move  # signed notional (long base) x pair return
        out[name] = float(tot)
    return out


DEFAULT_SCENARIOS = {  # HYPOTHETICAL shocks for sizing intuition (not historical events)
    "USD +3% vs all": {"USD": 3.0},
    "USD -3% vs all": {"USD": -3.0},
    "JPY +5% (risk-off)": {"JPY": 5.0},
    "CHF +10% (peg-break style)": {"CHF": 10.0},
    "GBP -5%": {"GBP": -5.0},
    "Commodity FX -4% (AUD/NZD/CAD)": {"AUD": -4.0, "NZD": -4.0, "CAD": -4.0},
}


def risk_contributions(notionals: pd.Series, returns: pd.DataFrame) -> pd.Series:
    cols = [c for c in notionals.index if c in returns.columns]
    if not cols:
        return pd.Series(dtype=float)
    cov = returns[cols].cov().to_numpy()
    w = notionals[cols].to_numpy()
    port = w @ cov @ w
    if port <= 0:
        return pd.Series(0.0, index=cols)
    return pd.Series(w * (cov @ w) / port, index=cols)


def vol_target_units(symbol: str, equity: float, target_vol_annual: float, realized_vol_annual: float, mids: Mapping[str, float],
                     account_ccy: str, cap_x_equity: float = 3.0) -> float:
    inst = REGISTRY.get(symbol)
    lev = min(cap_x_equity, target_vol_annual / max(realized_vol_annual, 1e-6))
    return lev * equity / (mids[symbol] * conversion_rate(inst.quote, account_ccy, mids))


def correlated_count(symbol: str, direction: int, positions: list[dict], corr: pd.DataFrame | None, threshold: float) -> int:
    """How many open positions would effectively be the SAME bet (|corr| >= threshold, same effective direction)."""
    if corr is None or symbol not in corr.columns:
        return 0
    n = 0
    for p in positions:
        s = p["symbol"]
        if s == symbol or s not in corr.columns:
            continue
        c = corr.loc[symbol, s]
        if abs(c) >= threshold and np.sign(c) * np.sign(p["units"]) == direction:
            n += 1
    return n
