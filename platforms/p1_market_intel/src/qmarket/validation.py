"""Data quality validation. Every dataset passes through here before storage/research.

Checks (severity):
  CRITICAL  non-positive prices, OHLC inconsistency, ask < bid, unsorted/duplicate timestamps
  MAJOR     missing bars beyond tolerance, extreme return outliers (robust z), stale prices
  MINOR     zero-range bars, weekend bars, abnormal spreads
A dataset FAILS if any CRITICAL check fails. Score in [0,1] summarises overall quality.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from qcore.timeutil import TF_MINUTES, fx_market_open, infer_timeframe

SEVERITY_WEIGHT = {"CRITICAL": 0.5, "MAJOR": 0.2, "MINOR": 0.05}


@dataclass
class CheckResult:
    name: str
    severity: str
    passed: bool
    count: int = 0
    detail: str = ""
    examples: list[str] = field(default_factory=list)


@dataclass
class QualityReport:
    symbol: str
    timeframe: str
    source: str
    rows: int
    start: str | None
    end: str | None
    checks: list[CheckResult]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks if c.severity == "CRITICAL")

    @property
    def score(self) -> float:
        s = 1.0
        for c in self.checks:
            if not c.passed:
                s -= SEVERITY_WEIGHT[c.severity]
        return max(0.0, round(s, 3))

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(passed=self.passed, score=self.score)
        return d

    def summary(self) -> str:
        bad = [f"{c.name}({c.count})" for c in self.checks if not c.passed]
        return f"{self.symbol} {self.timeframe} rows={self.rows} score={self.score} {'PASS' if self.passed else 'FAIL'}" + (f" issues: {', '.join(bad)}" if bad else "")


def _ex(idx: pd.Index, n: int = 5) -> list[str]:
    return [str(x) for x in list(idx[:n])]


class DataValidator:
    def __init__(self, outlier_z: float = 10.0, stale_run: int = 5, gap_tolerance: float = 0.02, max_spread_pips: float | None = None) -> None:
        self.outlier_z = outlier_z
        self.stale_run = stale_run
        self.gap_tolerance = gap_tolerance
        self.max_spread_pips = max_spread_pips

    def validate_bars(self, df: pd.DataFrame, symbol: str, timeframe: str | None = None, source: str = "unknown", pip_size: float = 0.0001) -> QualityReport:
        tf = timeframe or infer_timeframe(df.index)
        checks: list[CheckResult] = []
        idx = df.index

        dup = idx.duplicated()
        checks.append(CheckResult("duplicate_timestamps", "CRITICAL", not dup.any(), int(dup.sum()), examples=_ex(idx[dup])))
        checks.append(CheckResult("sorted_index", "CRITICAL", bool(idx.is_monotonic_increasing)))

        px = df[["open", "high", "low", "close"]]
        nan_rows = px.isna().any(axis=1)
        checks.append(CheckResult("missing_values", "CRITICAL", not nan_rows.any(), int(nan_rows.sum()), examples=_ex(idx[nan_rows])))
        nonpos = (px <= 0).any(axis=1)
        checks.append(CheckResult("non_positive_prices", "CRITICAL", not nonpos.any(), int(nonpos.sum()), examples=_ex(idx[nonpos])))
        eps = 1e-12
        incons = (df["high"] + eps < df[["open", "close"]].max(axis=1)) | (df["low"] - eps > df[["open", "close"]].min(axis=1)) | (df["high"] + eps < df["low"])
        checks.append(CheckResult("ohlc_consistency", "CRITICAL", not incons.any(), int(incons.sum()),
                                  "high must be >= open/close/low and low <= open/close", _ex(idx[incons])))

        # outliers: robust z-score of log returns (median/MAD)
        lr = np.log(df["close"]).diff().dropna()
        mad = (lr - lr.median()).abs().median()
        if mad > 0:
            rz = 0.6745 * (lr - lr.median()) / mad
            out = rz.abs() > self.outlier_z
            checks.append(CheckResult("return_outliers", "MAJOR", not out.any(), int(out.sum()),
                                      f"|robust z| > {self.outlier_z}", _ex(lr.index[out])))
        rng = (df["high"] - df["low"])
        med_rng = rng.median()
        if med_rng > 0:
            big = rng > 15 * med_rng
            checks.append(CheckResult("range_outliers", "MAJOR", not big.any(), int(big.sum()), "bar range > 15x median", _ex(idx[big])))

        # stale prices: identical OHLC repeated
        same = (px.diff().abs().sum(axis=1) == 0)
        runs = same.groupby((~same).cumsum()).cumsum()
        stale = runs >= self.stale_run
        checks.append(CheckResult("stale_prices", "MAJOR", not stale.any(), int(stale.sum()), f">= {self.stale_run} identical bars", _ex(idx[stale])))
        zero = rng == 0
        checks.append(CheckResult("zero_range_bars", "MINOR", zero.mean() < 0.01 if len(df) else True, int(zero.sum()), examples=_ex(idx[zero])))
        art = detect_snapshot_close(df)
        checks.append(CheckResult("snapshot_close_artifact", "MAJOR", not art["detected"], int(art["equal_open_close"]),
                                  "CLOSE ~= same-bar OPEN while the range is wide: the close is a start-of-period snapshot and "
                                  "HIGH/LOW occur AFTER it -> look-ahead if used as-is. Rebuild bars (rebuild_snapshot_bars).",
                                  [f"median |C-O|/range={art['median_body_to_range']:.3f}", f"open==close share={art['share_equal']:.1%}"]))

        # weekend bars and gaps
        if tf in ("D1", "W1"):
            wk = idx.dayofweek >= 5
            checks.append(CheckResult("weekend_bars", "MINOR", not wk.any(), int(wk.sum()), examples=_ex(idx[wk])))
            if tf == "D1" and len(idx) > 1:
                expected = pd.bdate_range(idx[0].normalize(), idx[-1].normalize(), tz="UTC")
                have = set(idx.normalize())
                missing = [d for d in expected if d not in have]
                # Jan 1 / Dec 25 are commonly absent from daily FX feeds; report but tolerate
                hard = [d for d in missing if not ((d.month == 1 and d.day == 1) or (d.month == 12 and d.day == 25))]
                frac = len(hard) / max(len(expected), 1)
                checks.append(CheckResult("missing_bars", "MAJOR", frac <= self.gap_tolerance, len(missing),
                                          f"{len(missing)} weekdays absent ({len(missing) - len(hard)} are Jan-1/Dec-25); {frac:.2%} unexplained",
                                          [str(d.date()) for d in hard[:10]]))
        else:
            step = pd.Timedelta(minutes=TF_MINUTES.get(tf, 1))
            gaps = idx.to_series().diff()
            big_gaps = gaps[gaps > step * 5]
            real = [ts for ts, g in big_gaps.items() if fx_market_open((ts - g).to_pydatetime()) and fx_market_open((ts - step).to_pydatetime())]
            checks.append(CheckResult("intraday_gaps", "MAJOR", len(real) <= max(1, int(len(idx) * self.gap_tolerance / 100)), len(real),
                                      "gaps > 5 bars while market open", [str(x) for x in real[:10]]))

        if "spread" in df.columns and df["spread"].notna().any():
            spr = df["spread"].dropna()
            neg = spr <= 0
            checks.append(CheckResult("non_positive_spread", "CRITICAL", not neg.any(), int(neg.sum()), "ask <= bid", _ex(spr.index[neg])))
            if self.max_spread_pips:
                wide = spr / pip_size > self.max_spread_pips
                checks.append(CheckResult("abnormal_spread", "MINOR", wide.mean() < 0.01, int(wide.sum()), f"> {self.max_spread_pips} pips", _ex(spr.index[wide])))
        else:
            checks.append(CheckResult("bid_ask_available", "MINOR", False, 0, "source has no bid/ask: costs will use ASSUMED spreads"))

        return QualityReport(symbol, tf, source, len(df), str(idx[0]) if len(idx) else None, str(idx[-1]) if len(idx) else None, checks)

    def validate_ticks(self, ticks: pd.DataFrame, symbol: str, source: str = "unknown") -> QualityReport:
        checks = []
        idx = ticks.index
        inv = ticks["ask"] < ticks["bid"]
        checks.append(CheckResult("crossed_quotes", "CRITICAL", not inv.any(), int(inv.sum()), examples=_ex(idx[inv])))
        nonpos = (ticks[["bid", "ask"]] <= 0).any(axis=1)
        checks.append(CheckResult("non_positive_prices", "CRITICAL", not nonpos.any(), int(nonpos.sum())))
        checks.append(CheckResult("sorted_index", "CRITICAL", bool(idx.is_monotonic_increasing)))
        mid = (ticks["bid"] + ticks["ask"]) / 2
        lr = np.log(mid).diff().dropna()
        mad = (lr - lr.median()).abs().median()
        if mad > 0:
            out = (0.6745 * (lr - lr.median()) / mad).abs() > self.outlier_z * 3
            checks.append(CheckResult("tick_outliers", "MAJOR", out.mean() < 1e-4, int(out.sum()), examples=_ex(lr.index[out])))
        return QualityReport(symbol, "TICK", source, len(ticks), str(idx[0]) if len(idx) else None, str(idx[-1]) if len(idx) else None, checks)


def detect_snapshot_close(df: pd.DataFrame, body_thresh: float = 0.05, equal_thresh: float = 0.30) -> dict:
    """Detects vendor bars whose CLOSE is a snapshot taken at the bar's start (Yahoo FX daily).
    Genuine bars have median |C-O|/(H-L) around 0.4-0.5; snapshot bars have ~0."""
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    body = ((df["close"] - df["open"]).abs() / rng).median()
    eq = int((df["close"] == df["open"]).sum())
    share = eq / max(len(df), 1)
    detected = bool(len(df) >= 30 and body == body and body < body_thresh and share > equal_thresh) or bool(len(df) >= 30 and body == body and body < 0.02)
    return {"detected": detected, "median_body_to_range": float(body) if body == body else float("nan"), "share_equal": share, "equal_open_close": eq}


def rebuild_snapshot_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Rebuild causal bars from start-of-period snapshots.

    New bar t spans snapshot_t -> snapshot_{t+1}:
        open = snapshot_t (vendor close_t), close = snapshot_{t+1} (vendor close_{t+1}),
        high = max(vendor high_t, open, close), low = min(vendor low_t, open, close).
    The last bar is dropped (its closing snapshot is not yet known).
    Residual caveat: the vendor's high/low window is not guaranteed to end exactly at the next
    snapshot (~80% of next snapshots fall inside it on the user's data), so H/L-dependent results
    remain approximate. Close-to-close research is exact."""
    snap = df["close"]
    nxt = snap.shift(-1)
    out = pd.DataFrame({
        "open": snap,
        "high": pd.concat([df["high"], snap, nxt], axis=1).max(axis=1),
        "low": pd.concat([df["low"], snap, nxt], axis=1).min(axis=1),
        "close": nxt,
    }, index=df.index)
    for extra in ("volume", "spread"):
        if extra in df.columns:
            out[extra] = df[extra]
    out = out.iloc[:-1]
    out.attrs.update(df.attrs)
    out.attrs["rebuilt_from_snapshots"] = True
    return out


def repair_spikes(df: pd.DataFrame, gap_mult: float = 12.0, wick_mult: float = 10.0) -> tuple[pd.DataFrame, int]:
    """Repair isolated bad prints that a vendor left in OHLC data.

    - Bad OPEN: open far from previous close (gap > gap_mult x median |open-prev close| and
      > 3 x median range) while the CLOSE is consistent with the previous close
      -> open := previous close.
    - Bad WICK: high/low extending > wick_mult x median range beyond the body
      -> clipped to the body.
    Only isolated prints are touched; genuine gaps where the close also moved are kept.
    """
    if len(df) < 30:
        return df, 0
    df = df.copy()
    o, h, l, c = (df[k].to_numpy(copy=True) for k in ("open", "high", "low", "close"))
    pc = np.r_[np.nan, c[:-1]]
    rng = np.median(h - l) or 1e-12
    gap = np.abs(o - pc)
    med_gap = np.nanmedian(gap) or 1e-12
    close_move = np.abs(c - pc)
    bad_open = (gap > gap_mult * med_gap) & (gap > 3 * rng) & (close_move < 3 * rng)
    o[bad_open] = pc[bad_open]
    body_hi, body_lo = np.maximum(o, c), np.minimum(o, c)
    bad_hi = (h - body_hi) > wick_mult * rng
    bad_lo = (body_lo - l) > wick_mult * rng
    h[bad_hi] = body_hi[bad_hi]
    l[bad_lo] = body_lo[bad_lo]
    df["open"], df["high"], df["low"] = o, h, l
    return df, int(bad_open.sum() + bad_hi.sum() + bad_lo.sum())


def clean_bars(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Conservative cleaning: drop duplicates/NaN/non-positive rows, repair OHLC envelope.
    Never interpolates prices (inventing data is worse than a documented gap)."""
    log: dict[str, int] = {}
    n0 = len(df)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    log["duplicates_dropped"] = n0 - len(df)
    bad = df[["open", "high", "low", "close"]].isna().any(axis=1) | (df[["open", "high", "low", "close"]] <= 0).any(axis=1)
    df = df[~bad]
    log["invalid_rows_dropped"] = int(bad.sum())
    df, log["spike_repairs"] = repair_spikes(df)
    hi = df[["open", "high", "low", "close"]].max(axis=1)
    lo = df[["open", "high", "low", "close"]].min(axis=1)
    fixed = int(((df["high"] != hi) | (df["low"] != lo)).sum())
    df = df.assign(high=hi, low=lo)
    log["ohlc_envelope_repaired"] = fixed
    if len(df):
        wk = df.index.dayofweek >= 5
        if wk.any() and (df.index.normalize() == df.index).all():  # daily data only
            df = df[~wk]
            log["weekend_rows_dropped"] = int(wk.sum())
    return df, log
