"""Mean-reversion family: z-score reversion, VWAP reversion, statistical arbitrage, pairs trading."""
from __future__ import annotations

import numpy as np
import pandas as pd

from qcore.indicators import efficiency_ratio
from qcore.instruments import REGISTRY

from ..stats import adf_
from .base import PortfolioStrategy, StrategySpec, combine, vol_target_scale
from .trend import COSTS


def _hysteresis(z: np.ndarray, entry: float, exit_: float, allowed: np.ndarray | None = None) -> np.ndarray:
    """-1/0/+1 state: enter short at z>entry, long at z<-entry, exit when |z|<exit."""
    out = np.zeros(len(z))
    pos = 0.0
    for i, v in enumerate(z):
        if v != v:
            out[i] = pos = 0.0
            continue
        if pos > 0 and v > -exit_:
            pos = 0.0
        elif pos < 0 and v < exit_:
            pos = 0.0
        if pos == 0 and (allowed is None or allowed[i]):
            if v > entry:
                pos = -1.0
            elif v < -entry:
                pos = 1.0
        out[i] = pos
    return out


class MeanReversion(PortfolioStrategy):
    strategy_id = "mean_reversion"
    default_params = {"lookback": 20, "entry_z": 2.0, "exit_z": 0.5, "max_er": 0.35, "target_vol": 0.08}
    param_grid = {"lookback": [10, 20, 40], "entry_z": [1.5, 2.0, 2.5]}
    spec = StrategySpec(
        name="Z-score Mean Reversion with trend filter", family="mean_reversion",
        hypothesis="In non-trending conditions, short-horizon deviations from a moving average are partly liquidity-driven "
                   "and revert; the efficiency-ratio filter avoids fading genuine trends.",
        formulation="z_t = (P_t - SMA_n(P)_t)/sd_n(P)_t; enter -sign(z) when |z| > z_in and ER_20 < ER_max; exit when |z| < z_out.",
        entry="z < -z_in -> long; z > z_in -> short; only if efficiency ratio below threshold (ranging market).",
        exit="|z| < z_out.",
        stop_loss="None in this template; the event-driven variant adds an ATR stop.",
        position_sizing="Vol targeting, 1/N.",
        cost_assumptions=COSTS, data_requirements="Close prices.",
    )

    def target_weights(self, data):
        n = len(data)
        w = {}
        for s, df in data.items():
            c = df["close"]
            z = ((c - c.rolling(self.lookback).mean()) / c.rolling(self.lookback).std()).to_numpy()
            allowed = (efficiency_ratio(c, 20) < self.max_er).to_numpy()
            st = _hysteresis(z, self.entry_z, self.exit_z, allowed)
            w[s] = pd.Series(st, index=df.index) * vol_target_scale(c, self.timeframe, self.target_vol) / n
        return combine(w)


class VWAPReversion(PortfolioStrategy):
    strategy_id = "vwap_reversion"
    default_params = {"window": 20, "entry_dev": 1.5, "exit_dev": 0.25, "target_vol": 0.08}
    param_grid = {"window": [10, 20, 50], "entry_dev": [1.0, 1.5, 2.0]}
    spec = StrategySpec(
        name="Rolling VWAP reversion", family="mean_reversion",
        hypothesis="Price tends to revert toward the volume-weighted average price where most liquidity transacted.",
        formulation="VWAP_t = sum(TP*V)/sum(V) over window (TP=(H+L+C)/3); d_t = (C_t - VWAP_t)/ATR-like sd; trade -sign(d) beyond entry_dev.",
        entry="|d| > entry_dev, fade the deviation.",
        exit="|d| < exit_dev.",
        stop_loss="None in template (portfolio risk engine).",
        position_sizing="Vol targeting, 1/N.",
        cost_assumptions=COSTS,
        data_requirements="Volume. Spot FX has NO consolidated volume: uses tick volume when available (Dukascopy/broker); "
                          "if volume is missing (Yahoo D1) the strategy falls back to TWAP and the report flags it.",
    )

    def target_weights(self, data):
        n = len(data)
        w = {}
        self.used_twap_fallback = []
        for s, df in data.items():
            tp = (df["high"] + df["low"] + df["close"]) / 3
            v = df["volume"] if "volume" in df and df["volume"].notna().any() and (df["volume"].fillna(0) > 0).any() else None
            if v is None:
                self.used_twap_fallback.append(s)
                vw = tp.rolling(self.window).mean()
            else:
                v = v.fillna(0)
                vw = (tp * v).rolling(self.window).sum() / v.rolling(self.window).sum().replace(0, np.nan)
            d = (df["close"] - vw) / (df["close"] - vw).rolling(self.window * 3, min_periods=self.window).std()
            st = _hysteresis(d.to_numpy(), self.entry_dev, self.exit_dev)
            w[s] = pd.Series(st, index=df.index) * vol_target_scale(df["close"], self.timeframe, self.target_vol) / n
        return combine(w)


class StatisticalArbitrage(PortfolioStrategy):
    strategy_id = "stat_arb"
    min_symbols = 4
    default_params = {"beta_window": 120, "resid_window": 20, "entry_z": 1.5, "exit_z": 0.3, "target_vol": 0.08}
    param_grid = {"resid_window": [10, 20, 40], "entry_z": [1.0, 1.5, 2.0]}
    spec = StrategySpec(
        name="Residual (factor-neutral) statistical arbitrage", family="stat_arb",
        hypothesis="After removing the common USD factor, idiosyncratic currency-pair moves mean-revert (Avellaneda & Lee 2010 adapted to FX).",
        formulation="Orient every pair as XXX/USD return r_s; F_t = mean_s r_s (USD factor); rolling beta_s; "
                    "e_s,t = r_s,t - beta_s F_t; X_s = cumulative sum of e over resid_window; z = standardised X; trade -sign(z).",
        entry="|z| > entry_z (fade the idiosyncratic move), legs sized to be factor-neutral on average.",
        exit="|z| < exit_z.",
        stop_loss="None in template.",
        position_sizing="Vol targeting per leg, 1/N; residual weights re-oriented to the traded pair direction.",
        cost_assumptions=COSTS, data_requirements=">= 4 USD pairs; close prices.",
        references=["Avellaneda & Lee (2010) Statistical arbitrage in the US equities market"],
    )

    def target_weights(self, data):
        usd = {s: df for s, df in data.items() if "USD" in (REGISTRY.get(s).base, REGISTRY.get(s).quote)}
        rets = {}
        orient = {}
        for s, df in usd.items():
            inst = REGISTRY.get(s)
            sgn = 1.0 if inst.quote == "USD" else -1.0  # XXX/USD orientation
            orient[s] = sgn
            rets[s] = sgn * np.log(df["close"]).diff()
        R = pd.DataFrame(rets)
        F = R.mean(axis=1)
        w = {}
        n = len(R.columns)
        for s in R.columns:
            cov = R[s].rolling(self.beta_window).cov(F)
            beta = cov / F.rolling(self.beta_window).var()
            e = R[s] - beta * F
            X = e.rolling(self.resid_window).sum()
            z = (X - X.rolling(self.beta_window).mean()) / X.rolling(self.beta_window).std()
            st = _hysteresis(z.to_numpy(), self.entry_z, self.exit_z)
            w[s] = pd.Series(st * orient[s], index=R.index) * vol_target_scale(usd[s]["close"], self.timeframe, self.target_vol) / n
        return combine(w).reindex(columns=list(data), fill_value=0.0)


class PairsTrading(PortfolioStrategy):
    strategy_id = "pairs_trading"
    min_symbols = 2
    default_params = {"leg_a": "AUDUSD", "leg_b": "NZDUSD", "formation": 250, "entry_z": 2.0, "exit_z": 0.5,
                      "adf_pvalue": 0.10, "retest_every": 20, "target_vol": 0.08}
    param_grid = {"formation": [120, 250], "entry_z": [1.5, 2.0, 2.5]}
    spec = StrategySpec(
        name="Cointegration pairs trading (Engle-Granger)", family="stat_arb",
        hypothesis="Two pairs driven by common fundamentals (e.g. AUD and NZD vs USD) share a stationary linear "
                   "combination; deviations of that spread revert.",
        formulation="On a rolling formation window: ln A = a + b ln B + u; ADF test on u (p < p_max required). "
                    "z_t = (u_t - mean)/sd; long spread (A, short b*B) when z < -z_in, short when z > z_in, exit |z| < z_out.",
        entry="|z| > entry_z AND spread stationary per ADF on the formation window (re-tested every retest_every bars).",
        exit="|z| < exit_z or cointegration test fails at re-test.",
        stop_loss="Trading disabled when ADF p-value exceeds threshold (structural break guard).",
        position_sizing="Leg A vol-targeted; leg B = -b x leg A notional (hedge ratio).",
        cost_assumptions=COSTS + " Two legs => double spread cost per round trip.",
        data_requirements="Two pairs with overlapping close history >= formation + 20.",
        references=["Engle & Granger (1987)", "Gatev, Goetzmann, Rouwenhorst (2006) Pairs trading"],
    )

    def target_weights(self, data):
        a, b = self.leg_a, self.leg_b
        if a not in data or b not in data:
            return pd.DataFrame(0.0, index=next(iter(data.values())).index, columns=list(data))
        la, lb = np.log(data[a]["close"]), np.log(data[b]["close"])
        j = pd.concat([la, lb], axis=1, keys=["a", "b"]).dropna()
        n = len(j)
        beta = np.full(n, np.nan)
        alpha = np.full(n, np.nan)
        ok = np.zeros(n, dtype=bool)
        pval = np.full(n, np.nan)
        F = self.formation
        last_test, last_ok, last_ab, last_p = -10**9, False, (np.nan, np.nan), np.nan
        for i in range(F, n):
            if i - last_test >= self.retest_every:
                y, x = j["a"].iloc[i - F : i].to_numpy(), j["b"].iloc[i - F : i].to_numpy()
                X = np.column_stack([np.ones(F), x])
                coef, *_ = np.linalg.lstsq(X, y, rcond=None)
                resid = y - X @ coef
                last_p = adf_(resid, maxlag=1, autolag=None)[1]
                last_ok = last_p < self.adf_pvalue
                last_ab = (coef[0], coef[1])
                last_test = i
            alpha[i], beta[i] = last_ab
            ok[i], pval[i] = last_ok, last_p
        spread = j["a"] - alpha - beta * j["b"]
        mu = spread.rolling(F // 2, min_periods=20).mean()
        sd = spread.rolling(F // 2, min_periods=20).std()
        z = ((spread - mu) / sd).to_numpy()
        st = _hysteresis(z, self.entry_z, self.exit_z, ok)
        st[~ok] = 0.0
        scale = vol_target_scale(data[a]["close"], self.timeframe, self.target_vol).reindex(j.index).fillna(0)
        wa = pd.Series(st, index=j.index) * scale / 2
        # ln A = a + b ln B  =>  hedge notional of B = -b x notional of A (both legs quoted in USD)
        wb = -wa * pd.Series(beta, index=j.index)
        out = pd.DataFrame(0.0, index=next(iter(data.values())).index, columns=list(data))
        out.loc[j.index, a] = wa.fillna(0).values
        out.loc[j.index, b] = wb.fillna(0).values
        self.diagnostics = pd.DataFrame({"z": z, "adf_p": pval, "beta": beta, "tradable": ok}, index=j.index)
        return out
