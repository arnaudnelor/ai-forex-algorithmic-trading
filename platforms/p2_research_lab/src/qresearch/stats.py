"""Statistical finance toolkit (research track): stationarity, cointegration, autocorrelation,
heteroskedasticity, GARCH(1,1), Hurst, half-life, return distribution diagnostics."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import optimize, stats
from statsmodels.stats.diagnostic import acorr_ljungbox, het_arch
from statsmodels.tsa.stattools import adfuller, coint, kpss


def adf_(x, **kw):
    """adfuller returning the classic tuple across statsmodels versions."""
    try:
        return adfuller(x, result_object=False, **kw)
    except TypeError:
        return adfuller(x, **kw)


def _het_arch(x, nlags):
    try:
        return het_arch(x, nlags=nlags, result_object=False)
    except TypeError:
        return het_arch(x, nlags=nlags)


def log_returns(close: pd.Series) -> pd.Series:
    return np.log(close).diff().dropna()


def stationarity(x: pd.Series) -> dict:
    """ADF (H0: unit root) and KPSS (H0: stationary) together - agreement matters."""
    x = x.dropna()
    adf = adf_(x, autolag="AIC")
    with np.errstate(all="ignore"):
        import warnings

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            k = kpss(x, regression="c", nlags="auto")
    verdict = "stationary" if adf[1] < 0.05 and k[1] > 0.05 else "non-stationary" if adf[1] > 0.05 and k[1] < 0.05 else "ambiguous"
    return {"adf_stat": float(adf[0]), "adf_p": float(adf[1]), "kpss_stat": float(k[0]), "kpss_p": float(k[1]), "verdict": verdict}


def cointegration(a: pd.Series, b: pd.Series) -> dict:
    j = pd.concat([np.log(a), np.log(b)], axis=1).dropna()
    t, p, crit = coint(j.iloc[:, 0], j.iloc[:, 1])
    X = np.column_stack([np.ones(len(j)), j.iloc[:, 1]])
    beta = np.linalg.lstsq(X, j.iloc[:, 0], rcond=None)[0]
    resid = j.iloc[:, 0] - X @ beta
    return {"eg_stat": float(t), "p_value": float(p), "hedge_ratio": float(beta[1]), "intercept": float(beta[0]),
            "half_life": half_life(resid), "cointegrated_5pct": bool(p < 0.05)}


def johansen(df: pd.DataFrame, det_order: int = 0, k_ar_diff: int = 1) -> dict:
    from statsmodels.tsa.vector_ar.vecm import coint_johansen

    r = coint_johansen(np.log(df.dropna()), det_order, k_ar_diff)
    rank = int(sum(r.lr1 > r.cvt[:, 1]))
    return {"trace_stats": r.lr1.tolist(), "crit_95": r.cvt[:, 1].tolist(), "rank_95": rank, "eigenvectors": r.evec.tolist()}


def half_life(spread: pd.Series) -> float | None:
    """Ornstein-Uhlenbeck half-life from AR(1) on spread differences."""
    s = spread.dropna()
    ds, lag = s.diff().dropna(), s.shift(1).dropna().iloc[1:]
    ds = ds.loc[lag.index]
    b = np.polyfit(lag.to_numpy(), ds.to_numpy(), 1)[0]
    return float(-math.log(2) / b) if b < 0 else None


def autocorrelation(r: pd.Series, lags: int = 10) -> dict:
    r = r.dropna()
    lb = acorr_ljungbox(r, lags=[lags], return_df=True)
    lb2 = acorr_ljungbox(r**2, lags=[lags], return_df=True)
    acf = [float(r.autocorr(k)) for k in range(1, lags + 1)]
    return {"acf": acf, "ljung_box_p": float(lb["lb_pvalue"].iloc[0]), "ljung_box_sq_p": float(lb2["lb_pvalue"].iloc[0])}


def arch_test(r: pd.Series, lags: int = 5) -> dict:
    lm, lm_p, f, f_p = _het_arch(r.dropna(), lags)
    return {"lm_stat": float(lm), "p_value": float(lm_p), "heteroskedastic_5pct": bool(lm_p < 0.05)}


def garch11(r: pd.Series, scale: float = 100.0) -> dict:
    """GARCH(1,1) by Gaussian MLE (own implementation, no external `arch` dependency).
    sigma2_t = omega + alpha e_{t-1}^2 + beta sigma2_{t-1}."""
    x = (r.dropna() * scale).to_numpy()
    x = x - x.mean()
    var0 = x.var()

    def nll(p):
        w, a, b = p
        if w <= 0 or a < 0 or b < 0 or a + b >= 0.9999:
            return 1e12
        s2 = np.empty_like(x)
        s2[0] = var0
        for t in range(1, len(x)):
            s2[t] = w + a * x[t - 1] ** 2 + b * s2[t - 1]
        return 0.5 * np.sum(np.log(2 * np.pi * s2) + x**2 / s2)

    res = optimize.minimize(nll, x0=[var0 * 0.05, 0.05, 0.9], method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-8, "fatol": 1e-8})
    w, a, b = res.x
    s2 = np.empty_like(x)
    s2[0] = var0
    for t in range(1, len(x)):
        s2[t] = w + a * x[t - 1] ** 2 + b * s2[t - 1]
    nxt = w + a * x[-1] ** 2 + b * s2[-1]
    return {"omega": float(w), "alpha": float(a), "beta": float(b), "persistence": float(a + b),
            "unconditional_vol": float(math.sqrt(w / (1 - a - b)) / scale) if a + b < 1 else None,
            "next_period_vol": float(math.sqrt(nxt) / scale), "converged": bool(res.success), "loglik": float(-res.fun),
            "conditional_vol": pd.Series(np.sqrt(s2) / scale, index=r.dropna().index)}


def hurst_exponent(x: pd.Series, max_lag: int = 100) -> float:
    """Variance-scaling Hurst estimate on log prices. ~0.5 random walk, >0.5 trending, <0.5 mean reverting."""
    y = np.log(x.dropna().to_numpy())
    lags = np.unique(np.logspace(0.3, math.log10(max_lag), 20).astype(int))
    tau = [np.std(y[l:] - y[:-l]) for l in lags]
    return float(np.polyfit(np.log(lags), np.log(tau), 1)[0])


def distribution(r: pd.Series) -> dict:
    r = r.dropna()
    jb = stats.jarque_bera(r)
    return {"mean": float(r.mean()), "std": float(r.std()), "skew": float(stats.skew(r)), "excess_kurtosis": float(stats.kurtosis(r)),
            "jarque_bera_p": float(jb.pvalue), "normal_5pct": bool(jb.pvalue > 0.05),
            "var_95_hist": float(-np.quantile(r, 0.05)), "worst": float(r.min()), "best": float(r.max())}


def full_diagnostics(close: pd.Series) -> dict:
    r = log_returns(close)
    g = garch11(r)
    g.pop("conditional_vol")
    return {"price_stationarity": stationarity(np.log(close)), "return_stationarity": stationarity(r),
            "autocorrelation": autocorrelation(r), "arch": arch_test(r), "garch11": g,
            "hurst": hurst_exponent(close), "distribution": distribution(r)}
