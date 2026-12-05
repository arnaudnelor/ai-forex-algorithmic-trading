"""Breakout family (event-driven, explicit stops and targets)."""
from __future__ import annotations

import numpy as np

from qcore.indicators import atr, donchian, rolling_percentile
from qcore.models import OrderType, Side

from ..engine_event import BarContext, EntryOrder
from .base import EventStrategyBase, StrategySpec

EV_COSTS = ("Fills at bid/ask (measured spread or the instrument's ASSUMED spread) + slippage; STOP entries get extra "
            "ATR-proportional slippage; stop-outs that gap fill at the worse open; SL assumed before TP inside one bar.")


class BreakoutTrading(EventStrategyBase):
    strategy_id = "breakout"
    default_params = {"channel": 20, "squeeze_pct": 0.35, "atr_n": 14, "sl_atr": 1.5, "tp_r": 2.0, "risk": 0.005, "max_bars": 20}
    param_grid = {"channel": [10, 20, 40], "tp_r": [1.5, 2.0, 3.0]}
    spec = StrategySpec(
        name="Volatility-compression channel breakout", family="breakout",
        hypothesis="Ranges with compressed volatility store order imbalance; a close outside the prior N-bar range after "
                   "compression starts an expansion move that outruns costs.",
        formulation="squeeze_t = pct_rank(ATR_t) < q; long if squeeze_{t-1} and C_t > max(H_{t-N..t-1}); short symmetric. "
                    "SL = entry -/+ k*ATR, TP = entry +/- R*k*ATR, time exit after M bars.",
        entry="Close outside the prior N-bar channel following a volatility squeeze; market order at next open.",
        exit="Take profit at R multiples of initial risk, or time exit after max_bars.",
        stop_loss="k x ATR from entry (initial risk = 1R).",
        position_sizing="Fixed fractional: risk% of equity per trade at the stop, leverage-capped.",
        cost_assumptions=EV_COSTS, data_requirements="OHLC (any timeframe).", timeframes=["M15", "H1", "D1"],
    )

    def prepare(self, data):
        for s, df in data.items():
            df["atr"] = atr(df, self.atr_n)
            df["hi"], df["lo"] = donchian(df, self.channel)
            df["squeeze"] = rolling_percentile(df["atr"], 120) < self.squeeze_pct
        return data

    def on_bar(self, ctx: BarContext):
        out = []
        for s, df in ctx.data.items():
            if ctx.has_position(s):
                continue
            i = ctx.i
            row_c, a = df["close"].iat[i], df["atr"].iat[i]
            if not (a == a) or not bool(df["squeeze"].iat[i - 1]):
                continue
            if row_c > df["hi"].iat[i]:
                sl = row_c - self.sl_atr * a
                out.append(EntryOrder(s, Side.BUY, sl, row_c + self.tp_r * self.sl_atr * a, risk_fraction=self.risk, max_bars=self.max_bars, tag="squeeze_breakout_up"))
            elif row_c < df["lo"].iat[i]:
                sl = row_c + self.sl_atr * a
                out.append(EntryOrder(s, Side.SELL, sl, row_c - self.tp_r * self.sl_atr * a, risk_fraction=self.risk, max_bars=self.max_bars, tag="squeeze_breakout_dn"))
        return out


class VolatilityBreakout(EventStrategyBase):
    strategy_id = "volatility_breakout"
    default_params = {"k": 0.6, "atr_n": 14, "sl_atr": 1.0, "tp_r": 1.5, "risk": 0.005, "max_bars": 1}
    param_grid = {"k": [0.4, 0.6, 0.8], "tp_r": [1.0, 1.5, 2.0]}
    spec = StrategySpec(
        name="Open-range volatility breakout (Williams-style)", family="breakout",
        hypothesis="A move of more than k times the previous bar's range away from the open signals directional "
                   "order flow that tends to continue for the rest of the bar.",
        formulation="Buy-stop at O_{t+1} + k*R_t, sell-stop at O_{t+1} - k*R_t (R_t = H_t - L_t). First touch wins (OCO "
                    "approximated: one order per side, cancel at bar end). SL = 1 ATR, TP = R x SL, exit after 1 bar.",
        entry="Stop orders placed relative to the next bar's open; valid for one bar.",
        exit="TP, SL or time exit at the next bar's open.",
        stop_loss="sl_atr x ATR.",
        position_sizing="Fixed fractional risk at the stop.",
        cost_assumptions=EV_COSTS, data_requirements="OHLC.", timeframes=["D1", "H1"],
        references=["Williams (1999) Long-Term Secrets to Short-Term Trading"],
    )

    def prepare(self, data):
        for df in data.values():
            df["atr"] = atr(df, self.atr_n)
            df["rng"] = df["high"] - df["low"]
        return data

    def on_bar(self, ctx: BarContext):
        out = []
        i = ctx.i
        if i + 1 >= len(next(iter(ctx.data.values()))):
            return out
        for s, df in ctx.data.items():
            if ctx.has_position(s):
                continue
            a, r = df["atr"].iat[i], df["rng"].iat[i]
            if not (a == a) or r <= 0:
                continue
            # The next open is unknown at decision time; triggers are anchored to the current close as
            # the best causal estimate of the next open (FX trades ~continuously, gaps are small intraweek).
            anchor = df["close"].iat[i]
            up, dn = anchor + self.k * r, anchor - self.k * r
            out.append(EntryOrder(s, Side.BUY, up - self.sl_atr * a, up + self.tp_r * self.sl_atr * a, OrderType.STOP, up,
                                  self.risk, max_bars=self.max_bars, tag="vb_long"))
            out.append(EntryOrder(s, Side.SELL, dn + self.sl_atr * a, dn - self.tp_r * self.sl_atr * a, OrderType.STOP, dn,
                                  self.risk, max_bars=self.max_bars, tag="vb_short"))
        return out
