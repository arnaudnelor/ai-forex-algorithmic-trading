"""NO-TRADE detection engine (module C). Capital protection beats trading frequency:
any single blocking condition turns the output into WAIT / NO_TRADE with explicit reasons."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd

from qcore.instruments import REGISTRY
from qcore.timeutil import TF_MINUTES, fx_market_open, session_label
from qmarket.adapters.calendar import events_near


@dataclass
class NoTradeConfig:
    max_spread_pips: dict[str, float] = field(default_factory=dict)  # per symbol hard cap
    default_max_spread_pips: float = 2.5
    spread_vs_median_mult: float = 2.5
    max_spread_to_atr: float = 0.15  # costs eat too much of a typical move
    vol_extreme_pct: float = 0.97
    vol_dead_pct: float = 0.03
    news_before_min: int = 30
    news_after_min: int = 30
    allowed_sessions: tuple[str, ...] | None = ("LONDON", "LONDON_NY_OVERLAP", "NEW_YORK", "TOKYO_LONDON_OVERLAP")
    stale_bars: int = 3
    regime_flips_window: int = 20
    max_regime_flips: int = 8
    min_history: int = 260


@dataclass
class NoTradeVerdict:
    blocked: bool
    reasons: list[str]
    checks: dict[str, bool]


class NoTradeEngine:
    def __init__(self, cfg: NoTradeConfig | None = None, intraday: bool = True) -> None:
        self.cfg = cfg or NoTradeConfig()
        self.intraday = intraday

    def check(self, symbol: str, F: pd.DataFrame, i: int, now: datetime | None, timeframe: str, spread_pips: float,
              spread_median_pips: float | None = None, events: list[dict] | None = None, risk_blocked: bool = False) -> NoTradeVerdict:
        c = self.cfg
        inst = REGISTRY.get(symbol)
        reasons: list[str] = []
        checks: dict[str, bool] = {}
        ts = F.index[i].to_pydatetime()
        bar_close = ts + timedelta(minutes=TF_MINUTES[timeframe])

        def flag(name: str, bad: bool, msg: str) -> None:
            checks[name] = not bad
            if bad:
                reasons.append(msg)

        flag("history", i < c.min_history, f"insufficient history ({i} < {c.min_history} bars)")
        cap = c.max_spread_pips.get(symbol, c.default_max_spread_pips)
        flag("spread_cap", spread_pips > cap, f"spread {spread_pips:.2f} pips > cap {cap}")
        if spread_median_pips:
            flag("spread_abnormal", spread_pips > c.spread_vs_median_mult * spread_median_pips,
                 f"spread {spread_pips:.2f} pips > {c.spread_vs_median_mult}x median ({spread_median_pips:.2f})")
        a = F["atr"].iat[i]
        if a == a and a > 0:
            ratio = inst.from_pips(spread_pips) / a
            flag("execution_cost", ratio > c.max_spread_to_atr, f"spread = {ratio:.0%} of ATR (> {c.max_spread_to_atr:.0%}): poor execution economics")
        vp = F["atr_pct"].iat[i]
        if vp == vp:
            flag("volatility_extreme", vp >= c.vol_extreme_pct, f"volatility at {vp:.0%} percentile (extreme)")
            if self.intraday:
                flag("volatility_dead", vp <= c.vol_dead_pct, f"volatility at {vp:.0%} percentile (no movement / thin liquidity)")
        lo = max(0, i - c.regime_flips_window)
        flips = int((F["regime"].iloc[lo : i + 1] != F["regime"].iloc[lo : i + 1].shift()).sum()) - 1
        flag("regime_stability", flips > c.max_regime_flips, f"regime changed {flips} times in {c.regime_flips_window} bars (unstable)")
        if self.intraday:
            sess = session_label(bar_close)
            if c.allowed_sessions is not None:
                flag("session", sess not in c.allowed_sessions, f"session {sess} not in allowed liquid sessions")
            flag("market_open", not fx_market_open(bar_close), "FX market closed")
            if now is not None:
                age = (now - bar_close).total_seconds() / 60
                flag("stale_data", age > c.stale_bars * TF_MINUTES[timeframe], f"data stale ({age:.0f} min old)")
        if events:
            near = events_near(events, bar_close, {inst.base, inst.quote}, c.news_before_min, c.news_after_min)
            flag("news", bool(near), "high-impact news window: " + "; ".join(f"{e['currency']} {e['title']} @ {e['ts']:%H:%M}Z" for e in near[:3]))
        flag("risk_engine", risk_blocked, "risk engine has blocked new entries")
        return NoTradeVerdict(bool(reasons), reasons, checks)
