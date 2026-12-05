"""Per-instrument quantitative metrics (daily bars, optional hourly bars).

All values use data up to the last COMPLETED bar. Returns on futures roll days are excluded
from volatility / momentum because continuous front-month series jump at the roll.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from qcore.indicators import adx, atr, efficiency_ratio, ema, rolling_percentile, rsi, sma
from qmarket.analytics import classify_regime_series

TRADING_DAYS = {"forex": 260, "crypto": 365}


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    line = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    sig = line.ewm(span=signal, adjust=False).mean()
    return line, sig, line - sig


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ret(c: pd.Series, n: int) -> float | None:
    return _f(c.iloc[-1] / c.iloc[-1 - n] - 1) if len(c) > n else None


def daily_metrics(df: pd.DataFrame, asset_class: str, roll_days: set | None = None) -> dict:
    """Core metrics from daily bars. `roll_days` = dates whose return must be ignored."""
    c, h, l = df["close"], df["high"], df["low"]
    ppy = TRADING_DAYS.get(asset_class, 252)
    lr = np.log(c).diff()
    if roll_days:
        mask = df.index.normalize().isin(pd.DatetimeIndex(list(roll_days)))
        lr = lr.mask(mask)
    a14 = atr(df, 14)
    vol20 = lr.rolling(20, min_periods=15).std() * math.sqrt(ppy)
    vol252 = lr.rolling(252, min_periods=120).std() * math.sqrt(ppy)
    vol_pct = rolling_percentile(vol20, 500)
    m_line, m_sig, m_hist = macd(c)
    e20, e50 = ema(c, 20), ema(c, 50)
    s50, s200 = sma(c, 50), sma(c, 200)
    peak = c.rolling(252, min_periods=20).max()
    dd = c / peak - 1
    mdd_252 = (c.iloc[-252:] / c.iloc[-252:].cummax() - 1).min()
    r = lambda n: lr.iloc[-n:].sum() if len(lr) > n else np.nan  # noqa: E731  roll-safe log return
    def tstat(n):  # vol-adjusted momentum: n-day log return / (daily vol * sqrt n)
        sd = lr.iloc[-252:].std()
        v = r(n)
        return _f(v / (sd * math.sqrt(n))) if sd and sd > 0 and v == v else None

    vol_ = df["volume"] if "volume" in df else pd.Series(np.nan, index=df.index)
    has_vol = bool(vol_.fillna(0).iloc[-60:].gt(0).mean() > 0.8)
    tr_today = max(h.iloc[-1] - l.iloc[-1], abs(h.iloc[-1] - c.iloc[-2]), abs(l.iloc[-1] - c.iloc[-2])) if len(c) > 1 else np.nan
    daily_sd = lr.iloc[-61:-1].std()
    reg = classify_regime_series(df)
    w = df.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    w_slope = ema(w["close"], 20).diff().iloc[-1] if len(w) > 25 else np.nan
    return {
        "last_date": str(df.index[-1].date()),
        "price": _f(c.iloc[-1]),
        "chg_1d": _ret(c, 1), "chg_5d": _ret(c, 5), "chg_21d": _ret(c, 21), "chg_63d": _ret(c, 63), "chg_126d": _ret(c, 126), "chg_252d": _ret(c, 252),
        "ytd": _f(c.iloc[-1] / c[c.index.year == c.index[-1].year].iloc[0] - 1) if len(c) else None,
        "vol_20d": _f(vol20.iloc[-1]), "vol_252d": _f(vol252.iloc[-1]), "vol_percentile": _f(vol_pct.iloc[-1]),
        "atr14": _f(a14.iloc[-1]), "atr_pct": _f(a14.iloc[-1] / c.iloc[-1]),
        "rsi14": _f(rsi(c, 14).iloc[-1]),
        "macd": _f(m_line.iloc[-1]), "macd_signal": _f(m_sig.iloc[-1]), "macd_hist": _f(m_hist.iloc[-1]),
        "ema20": _f(e20.iloc[-1]), "ema50": _f(e50.iloc[-1]), "sma50": _f(s50.iloc[-1]), "sma200": _f(s200.iloc[-1]),
        "ema50_slope_atr": _f((e50.iloc[-1] - e50.iloc[-6]) / a14.iloc[-1]) if len(c) > 60 else None,
        "dist_ema20_atr": _f((c.iloc[-1] - e20.iloc[-1]) / a14.iloc[-1]),
        "er20": _f(efficiency_ratio(c, 20).iloc[-1]), "adx14": _f(adx(df, 14).iloc[-1]),
        "mom_t_5": tstat(5), "mom_t_21": tstat(21), "mom_t_63": tstat(63),
        "mom_t_126_skip5": _f((r(131) - r(5)) / (lr.iloc[-252:].std() * math.sqrt(126))) if len(lr) > 140 and lr.iloc[-252:].std() > 0 else None,
        "sharpe_63d": _f(lr.iloc[-63:].mean() / lr.iloc[-63:].std() * math.sqrt(ppy)) if len(lr) > 63 and lr.iloc[-63:].std() > 0 else None,
        "sharpe_252d": _f(lr.iloc[-252:].mean() / lr.iloc[-252:].std() * math.sqrt(ppy)) if len(lr) > 252 and lr.iloc[-252:].std() > 0 else None,
        "drawdown_now": _f(dd.iloc[-1]), "max_drawdown_252d": _f(mdd_252),
        "avg_volume_20d": _f(vol_.iloc[-20:].mean()) if has_vol else None,
        "avg_dollar_volume_20d": _f((vol_ * c).iloc[-20:].mean()) if has_vol else None,
        "tr_over_atr": _f(tr_today / a14.iloc[-2]) if len(a14) > 2 else None,
        "move_z_1d": _f(lr.iloc[-1] / daily_sd) if daily_sd and daily_sd > 0 and lr.iloc[-1] == lr.iloc[-1] else None,
        "regime": str(reg.iloc[-1]),
        "weekly_trend": int(np.sign(w_slope)) if w_slope == w_slope else 0,
        "swing_high_20": _f(h.iloc[-21:-1].max()), "swing_low_20": _f(l.iloc[-21:-1].min()),
        "high_252": _f(h.iloc[-252:].max()), "low_252": _f(l.iloc[-252:].min()),
        "bars": int(len(df)),
    }


def hourly_metrics(df: pd.DataFrame) -> dict:
    """Intraday context for day-trading / scalping profiles (hourly bars, last ~1 month)."""
    if df is None or len(df) < 60:
        return {}
    c = df["close"]
    a = atr(df, 14)
    lr = np.log(c).diff()
    return {"h1_last": str(df.index[-1]), "h1_atr_pct": _f(a.iloc[-1] / c.iloc[-1]),
            "h1_trend": int(np.sign(ema(c, 50).diff(5).iloc[-1])) if len(c) > 60 else 0,
            "h1_mom_t_24": _f(lr.iloc[-24:].sum() / (lr.iloc[-240:].std() * math.sqrt(24))) if lr.iloc[-240:].std() > 0 else None,
            "h1_rsi": _f(rsi(c, 14).iloc[-1]), "h1_er": _f(efficiency_ratio(c, 24).iloc[-1])}


def correlation(closes: dict[str, pd.Series], window: int = 60) -> dict:
    rets = pd.DataFrame({k: np.log(v).diff() for k, v in closes.items()}).dropna(how="all").iloc[-window:]
    cm = rets.corr(min_periods=int(window * 0.6)).round(3)
    return {"ids": list(cm.columns), "matrix": [[None if v != v else float(v) for v in row] for row in cm.to_numpy()]}
