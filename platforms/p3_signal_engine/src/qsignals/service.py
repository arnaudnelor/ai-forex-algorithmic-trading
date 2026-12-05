"""SignalService: features -> no-trade gate -> engines -> grading -> ranking -> Signal.

Confidence score (0-100) is a HEURISTIC agreement score, documented below. It is NOT a
probability of success. The probability-like fields (empirical_win_rate, its lower 95% CI,
expectancy in R) come only from out-of-sample calibration stored in `strategy_stats`; when
absent the signal is marked unvalidated and can be at most WEAK.

Score components (weights):
  mtf_alignment 0.30  share of higher timeframes whose EMA50 slope agrees with the direction
  regime_fit    0.20  1 if the current regime is one the engine is designed for
  strength      0.20  engine-specific signal strength (e.g. breakout distance in ATR)
  rr_quality    0.15  min(1, R:R / 3)
  cost_quality  0.15  1 - min(1, spread / (0.15 x ATR))

Grades:
  INVALID   R:R < min_rr, stop on wrong side, or non-finite prices
  NO_TRADE  any no-trade condition (direction = WAIT)
  STRONG    validated (n >= 30, expectancy lower CI > 0, in this regime if known) and score >= 70
  MODERATE  validated and score >= 50
  WEAK      everything else (incl. unvalidated or negative-expectancy engines)
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from qcore.instruments import REGISTRY
from qcore.models import Direction, Regime, Signal, SignalGrade, utcnow
from qcore.timeutil import TF_MINUTES, session_label

from .engines import DEFAULT_ENGINES, Candidate, SignalEngineBase
from .features import PROFILES, build_mtf
from .notrade import NoTradeEngine

log = logging.getLogger(__name__)
WEIGHTS = {"mtf_alignment": 0.30, "regime_fit": 0.20, "strength": 0.20, "rr_quality": 0.15, "cost_quality": 0.15}


@dataclass
class SignalConfig:
    profile: str = "scalping"
    min_rr: float = 1.2
    expiry_bars: int = 3
    strong_score: float = 70.0
    moderate_score: float = 50.0
    min_validated_trades: int = 30


@dataclass
class StatsProvider:
    """Validated per-engine statistics (from qsignals.evaluation.calibrate / strategy_stats)."""

    rows: dict[tuple[str, str, str], dict] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows: list[dict]) -> "StatsProvider":
        return cls({(r["strategy_id"], r["symbol"], r["timeframe"]): r for r in rows})

    def get(self, engine_id: str, symbol: str, timeframe: str) -> dict | None:
        return self.rows.get((engine_id, symbol, timeframe))


class SignalService:
    def __init__(self, engines: list[SignalEngineBase] | None = None, notrade: NoTradeEngine | None = None,
                 stats: StatsProvider | None = None, cfg: SignalConfig | None = None) -> None:
        self.cfg = cfg or SignalConfig()
        self.engines = engines or DEFAULT_ENGINES
        self.notrade = notrade or NoTradeEngine(intraday=self.cfg.profile != "swing")
        self.stats = stats or StatsProvider()
        self.timeframes = PROFILES[self.cfg.profile]
        self.base_tf = self.timeframes[0]
        self.htfs = self.timeframes[1:]

    def features(self, base: pd.DataFrame) -> pd.DataFrame:
        return build_mtf(base, self.cfg.profile)

    # ------------------------------------------------------------------ scoring
    def _score(self, c: Candidate, F: pd.DataFrame, i: int, spread_pips: float, symbol: str) -> dict:
        inst = REGISTRY.get(symbol)
        want = 1 if c.direction is Direction.BUY else -1
        slopes = [F[f"{tf}_slope"].iat[i] for tf in self.htfs if f"{tf}_slope" in F and F[f"{tf}_slope"].iat[i] == F[f"{tf}_slope"].iat[i]]
        mtf = float(np.mean([s == want for s in slopes])) if slopes else 0.5
        if c.engine_id == "eng_mean_reversion":  # reversion wants NON-trending HTFs, not aligned ones
            mtf = float(np.mean([s != -want for s in slopes])) if slopes else 0.5
        a = F["atr"].iat[i]
        comp = {
            "mtf_alignment": mtf,
            "regime_fit": 1.0 if F["regime"].iat[i] in c.preferred_regimes else 0.0,
            "strength": float(np.clip(c.strength, 0, 1)),
            "rr_quality": float(min(1.0, c.risk_reward / 3)),
            "cost_quality": float(1 - min(1.0, inst.from_pips(spread_pips) / (0.15 * a))) if a == a and a > 0 else 0.0,
        }
        comp["score"] = round(100 * sum(WEIGHTS[k] * v for k, v in comp.items() if k in WEIGHTS), 1)
        return comp

    def _grade(self, c: Candidate, score: float, st: dict | None, regime: str) -> tuple[SignalGrade, str]:
        if not all(np.isfinite([c.entry, c.stop_loss, c.take_profit])) or c.risk_reward < self.cfg.min_rr:
            return SignalGrade.INVALID, f"R:R {c.risk_reward:.2f} below minimum {self.cfg.min_rr}"
        wrong = (c.direction is Direction.BUY and c.stop_loss >= c.entry) or (c.direction is Direction.SELL and c.stop_loss <= c.entry)
        if wrong:
            return SignalGrade.INVALID, "stop on wrong side of entry"
        if not st:
            return SignalGrade.WEAK, "engine not yet validated out-of-sample (no statistics)"
        if not st.get("validated"):
            return SignalGrade.WEAK, f"engine statistics not significant (n={st['n_trades']}, expectancy {st['expectancy_r']:+.2f}R)"
        reg = (st.get("by_regime") or {}).get(regime)
        if reg and reg.get("n_trades", 0) >= 15 and (reg.get("expectancy_r") or 0) <= 0:
            return SignalGrade.WEAK, f"engine has non-positive expectancy in regime {regime}"
        if score >= self.cfg.strong_score:
            return SignalGrade.STRONG, "validated engine and high agreement score"
        if score >= self.cfg.moderate_score:
            return SignalGrade.MODERATE, "validated engine, moderate agreement score"
        return SignalGrade.WEAK, "validated engine but low agreement score"

    # ------------------------------------------------------------------ main
    def generate_at(self, symbol: str, F: pd.DataFrame, i: int, now: datetime | None = None, spread_pips: float | None = None,
                    spread_median_pips: float | None = None, events: list[dict] | None = None, risk_blocked: bool = False) -> Signal:
        inst = REGISTRY.get(symbol)
        tf = self.base_tf
        ts = F.index[i].to_pydatetime() + timedelta(minutes=TF_MINUTES[tf])  # decision at bar close
        if spread_pips is None:
            sp = F["spread"].iat[i] if "spread" in F else np.nan
            spread_pips = inst.to_pips(sp) if sp == sp else inst.assumed_spread_pips
        a = F["atr"].iat[i]
        regime = F["regime"].iat[i]
        vol = {"atr_pips": round(inst.to_pips(a), 2) if a == a else None,
               "atr_percentile": round(float(F["atr_pct"].iat[i]), 3) if F["atr_pct"].iat[i] == F["atr_pct"].iat[i] else None}
        expires = ts + timedelta(minutes=TF_MINUTES[tf] * self.cfg.expiry_bars)
        base_kwargs = dict(symbol=symbol, timeframe=tf, ts=ts, expires_at=expires, regime=Regime(regime), volatility=vol,
                           spread_pips=round(spread_pips, 2), session=session_label(ts))
        verdict = self.notrade.check(symbol, F, i, now, tf, spread_pips, spread_median_pips, events, risk_blocked)
        if verdict.blocked:
            return Signal(direction=Direction.WAIT, grade=SignalGrade.NO_TRADE, strategy_id="no_trade_engine", spread_ok="spread_cap" in verdict.checks and verdict.checks["spread_cap"],
                          explanation="NO TRADE: " + "; ".join(verdict.reasons), no_trade_reasons=verdict.reasons,
                          justification={"checks": verdict.checks}, **base_kwargs)
        cands = [c for c in (e.evaluate(F, i, self.htfs) for e in self.engines) if c is not None]
        if not cands:
            return Signal(direction=Direction.WAIT, grade=SignalGrade.NO_TRADE, strategy_id="none", spread_ok=True,
                          explanation="WAIT: no engine found a qualifying setup; conditions are tradable but there is no edge to act on.",
                          justification={"checks": verdict.checks}, **base_kwargs)
        scored = []
        for c in cands:
            comp = self._score(c, F, i, spread_pips, symbol)
            st = self.stats.get(c.engine_id, symbol, tf)
            grade, why = self._grade(c, comp["score"], st, regime)
            lb = (st or {}).get("expectancy_r") if st and st.get("validated") else None
            scored.append((c, comp, st, grade, why, lb))
        order = {SignalGrade.STRONG: 0, SignalGrade.MODERATE: 1, SignalGrade.WEAK: 2, SignalGrade.INVALID: 3}
        scored.sort(key=lambda x: (order[x[3]], -(x[5] or -9), -x[1]["score"]))
        c, comp, st, grade, why, _ = scored[0]
        conflicts = {s[0].direction for s in scored if s[3] != SignalGrade.INVALID}
        notes = []
        if len(conflicts) > 1:
            grade = SignalGrade.WEAK if grade in (SignalGrade.STRONG, SignalGrade.MODERATE) else grade
            notes.append("engines disagree on direction -> downgraded to WEAK")
        agreeing = [s[0].engine_id for s in scored if s[0].direction is c.direction and s[3] != SignalGrade.INVALID]
        expl = [f"{c.direction.value} {symbol} by {c.engine_id}: " + "; ".join(c.rationale),
                f"regime {regime}; session {base_kwargs['session']}; spread {spread_pips:.2f} pips",
                f"grade {grade.value}: {why}"] + notes
        if st:
            expl.append(f"OOS stats: n={st['n_trades']}, win rate {st['win_rate']:.0%} (95% CI low {st['win_rate_ci_low']:.0%}), "
                        f"expectancy {st['expectancy_r']:+.2f}R")
        prec = inst.price_precision
        return Signal(
            direction=c.direction if grade != SignalGrade.INVALID else Direction.WAIT, grade=grade, strategy_id=c.engine_id,
            entry=round(c.entry, prec), stop_loss=round(c.stop_loss, prec), take_profit=round(c.take_profit, prec),
            risk_reward=round(c.risk_reward, 2), confidence_score=comp["score"], spread_ok=True,
            empirical_win_rate=(st or {}).get("win_rate"), empirical_win_rate_ci_low=(st or {}).get("win_rate_ci_low"),
            empirical_expectancy_r=(st or {}).get("expectancy_r"), empirical_sample_size=(st or {}).get("n_trades"),
            explanation=" | ".join(expl),
            justification={"score_components": comp, "weights": WEIGHTS, "agreeing_engines": agreeing,
                           "all_candidates": [{"engine": s[0].engine_id, "direction": s[0].direction.value, "grade": s[3].value, "score": s[1]["score"]} for s in scored],
                           "validated_stats": st, "checks": verdict.checks,
                           "confidence_score_note": "heuristic agreement score, not a probability"},
            **base_kwargs,
        )

    def latest(self, symbol: str, base: pd.DataFrame, **kw) -> Signal:
        F = self.features(base)
        return self.generate_at(symbol, F, len(F) - 1, **kw)

    @staticmethod
    def rank(signals: list[Signal]) -> list[Signal]:
        order = {SignalGrade.STRONG: 0, SignalGrade.MODERATE: 1, SignalGrade.WEAK: 2, SignalGrade.INVALID: 3, SignalGrade.NO_TRADE: 4}
        ranked = sorted(signals, key=lambda s: (order[s.grade], -(s.empirical_expectancy_r or -9), -s.confidence_score))
        for k, s in enumerate(ranked, 1):
            s.rank = k
        return ranked
