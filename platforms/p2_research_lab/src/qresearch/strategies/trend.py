"""Trend & momentum family: MA crossover, trend following, time-series momentum, dual momentum."""
from __future__ import annotations

import numpy as np
import pandas as pd

from qcore.indicators import atr, donchian, ema

from .base import PortfolioStrategy, StrategySpec, combine, sign, vol_target_scale

COSTS = ("Rebalance at next open at bid/ask: half measured spread (or the instrument's ASSUMED spread when the "
         "data has no bid/ask) + slippage per side + commission per the CostModel. Robustness re-runs at 2x and 3x spread.")


class MovingAverageCrossover(PortfolioStrategy):
    strategy_id = "ma_crossover"
    default_params = {"fast": 20, "slow": 100, "target_vol": 0.08}
    param_grid = {"fast": [10, 20, 50], "slow": [50, 100, 200]}
    spec = StrategySpec(
        name="Moving Average Crossover", family="trend",
        hypothesis="FX returns exhibit weak positive autocorrelation at multi-week horizons (trend persistence driven by "
                   "slow-moving macro flows), so the sign of a fast-minus-slow EMA predicts the sign of next-period returns.",
        formulation="s_t = sign(EMA_fast(P)_t - EMA_slow(P)_t);  w_t = s_t * min(sigma* / sigma_hat_t, 3) / N",
        entry="Long when EMA_fast > EMA_slow, short when below (always in the market once warmed up).",
        exit="Position flips when the crossover reverses.",
        stop_loss="No price stop; risk is controlled by volatility targeting and the portfolio risk engine.",
        position_sizing="Volatility targeting: sigma* annual per instrument, 20-bar realised vol, leverage cap 3x, 1/N across pairs.",
        cost_assumptions=COSTS, data_requirements="OHLC bars, >= slow+20 bars of history.",
    )

    def target_weights(self, data):
        n = len(data)
        w = {}
        for s, df in data.items():
            sig = sign(ema(df["close"], self.fast) - ema(df["close"], self.slow))
            w[s] = sig * vol_target_scale(df["close"], self.timeframe, self.target_vol) / n
        return combine(w)


class TrendFollowing(PortfolioStrategy):
    strategy_id = "trend_following"
    default_params = {"entry_n": 55, "exit_n": 20, "target_vol": 0.08}
    param_grid = {"entry_n": [20, 55, 100], "exit_n": [10, 20, 40]}
    spec = StrategySpec(
        name="Donchian Trend Following (Turtle-style)", family="trend",
        hypothesis="Breaks of multi-month price extremes mark the start of persistent moves; holding until a shorter "
                   "opposite extreme is broken captures fat right-tail trends while cutting losers.",
        formulation="Long if C_t > max(H_{t-N_e..t-1}); exit long if C_t < min(L_{t-N_x..t-1}); symmetric short. "
                    "w_t = state_t * min(sigma*/sigma_hat_t, 3) / N",
        entry="Close breaks the prior N_entry-bar high (long) or low (short).",
        exit="Close breaks the prior N_exit-bar low (long exit) or high (short exit).",
        stop_loss="Implicit channel stop (N_exit channel).",
        position_sizing="Volatility targeting per instrument, 1/N across pairs.",
        cost_assumptions=COSTS, data_requirements="OHLC bars, >= entry_n+20 bars.",
        references=["Faith (2007) Way of the Turtle", "Hurst, Ooi, Pedersen (2017) A Century of Evidence on Trend-Following"],
    )

    def target_weights(self, data):
        n = len(data)
        w = {}
        for s, df in data.items():
            up, dn = donchian(df, self.entry_n)
            xh, xl = donchian(df, self.exit_n)
            c = df["close"].to_numpy()
            state = np.zeros(len(df))
            pos = 0.0
            upv, dnv, xhv, xlv = up.to_numpy(), dn.to_numpy(), xh.to_numpy(), xl.to_numpy()
            for i in range(len(df)):
                if pos > 0 and c[i] < xlv[i]:
                    pos = 0.0
                elif pos < 0 and c[i] > xhv[i]:
                    pos = 0.0
                if pos == 0:
                    if c[i] > upv[i]:
                        pos = 1.0
                    elif c[i] < dnv[i]:
                        pos = -1.0
                state[i] = pos
            w[s] = pd.Series(state, index=df.index) * vol_target_scale(df["close"], self.timeframe, self.target_vol) / n
        return combine(w)


class TimeSeriesMomentum(PortfolioStrategy):
    strategy_id = "momentum"
    default_params = {"lookback": 60, "skip": 0, "target_vol": 0.08}
    param_grid = {"lookback": [20, 60, 120, 250], "skip": [0, 5]}
    spec = StrategySpec(
        name="Time-Series Momentum", family="momentum",
        hypothesis="An instrument's own past return over 1-12 months predicts its future return (Moskowitz, Ooi & Pedersen 2012).",
        formulation="r_t^{(L)} = ln(P_{t-skip}/P_{t-skip-L});  w_t = sign(r_t^{(L)}) * min(sigma*/sigma_hat_t, 3) / N",
        entry="Long if trailing L-bar return > 0, short if < 0.",
        exit="Re-evaluated every bar; flips with the sign of trailing return.",
        stop_loss="None (vol targeting + portfolio risk engine).",
        position_sizing="Volatility targeting, 1/N.",
        cost_assumptions=COSTS, data_requirements="Close prices, >= L+skip+20 bars.",
        references=["Moskowitz, Ooi, Pedersen (2012) Time series momentum, JFE"],
    )

    def target_weights(self, data):
        n = len(data)
        w = {}
        for s, df in data.items():
            r = np.log(df["close"]).shift(self.skip).diff(self.lookback)
            w[s] = sign(r) * vol_target_scale(df["close"], self.timeframe, self.target_vol) / n
        return combine(w)


class DualMomentum(PortfolioStrategy):
    strategy_id = "dual_momentum"
    min_symbols = 3
    default_params = {"lookback": 120, "top_k": 2, "target_vol": 0.08, "rebalance_every": 5}
    param_grid = {"lookback": [60, 120, 250], "top_k": [1, 2, 3]}
    spec = StrategySpec(
        name="Dual Momentum (relative + absolute), FX adaptation", family="momentum",
        hypothesis="Cross-sectional winners keep outperforming (relative momentum) but only when their own trend is "
                   "positive (absolute momentum filter), reducing crash exposure (Antonacci 2014).",
        formulation="rank_t(s) by r_t^{(L)}(s); long top-k with r>0, short bottom-k with r<0; weights vol-targeted, "
                    "rebalanced every R bars. FX has no risk-free 'cash' leg here (carry ignored - see limitations).",
        entry="Enter on rebalance days for qualifying top/bottom ranked pairs.",
        exit="Exit when a pair leaves the top/bottom-k or fails the absolute filter at a rebalance.",
        stop_loss="None (vol targeting + portfolio risk engine).",
        position_sizing="Vol targeting, equal risk across selected legs.",
        cost_assumptions=COSTS + " Swap/carry is NOT modelled (requires broker financing rates).",
        data_requirements=">= 3 pairs, close prices.",
        references=["Antonacci (2014) Dual Momentum Investing"],
    )

    def target_weights(self, data):
        closes = pd.DataFrame({s: df["close"] for s, df in data.items()})
        r = np.log(closes).diff(self.lookback)
        scale = pd.DataFrame({s: vol_target_scale(df["close"], self.timeframe, self.target_vol) for s, df in data.items()})
        w = pd.DataFrame(0.0, index=closes.index, columns=closes.columns)
        last = None
        for i, ts in enumerate(closes.index):
            if r.loc[ts].isna().all():
                continue
            if last is None or i - last >= self.rebalance_every:
                row = r.loc[ts].dropna()
                ranked = row.sort_values(ascending=False)
                k = min(self.top_k, len(ranked) // 2 or 1)
                sel = {}
                for s in ranked.index[:k]:
                    if ranked[s] > 0:
                        sel[s] = 1.0
                for s in ranked.index[-k:]:
                    if ranked[s] < 0:
                        sel[s] = -1.0
                cur = pd.Series(0.0, index=closes.columns)
                for s, d in sel.items():
                    cur[s] = d / max(len(sel), 1)
                last = i
            w.loc[ts] = cur * scale.loc[ts]
        return w
