"""Independent risk engine.

- pre_trade(): every OrderIntent must pass here; the returned RiskDecision is HMAC-signed
  and is the only thing the order manager accepts (see qcore.security).
- monitor(): portfolio-level surveillance (daily loss, drawdown, VaR, exposure). On a breach it
  runs the predefined procedure: (1) block new entries, (2) alert, (3) record the incident,
  (4) reconcile positions, (5) apply the configured safe-shutdown policy.
- Strategy-level suspension after consecutive losses / strategy drawdown.
- Existing positions are NEVER liquidated automatically unless liquidation_policy == 'flatten'
  AND liquidation_policy_tested == True (a human confirms the flatten procedure was tested).
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum

import pandas as pd

from qcore.audit import AuditTrail
from qcore.bus import EventBus
from qcore.db import Repository
from qcore.fx import conversion_rate
from qcore.instruments import REGISTRY
from qcore.models import ClosedTrade, OrderIntent, RiskCheck, RiskDecision, new_id, utcnow
from qcore.security import DecisionSigner

from .analytics import correlated_count, currency_exposure, position_notionals, var_cvar
from .limits import RiskLimits

log = logging.getLogger(__name__)


class RiskState(str, Enum):
    NORMAL = "NORMAL"
    ENTRIES_BLOCKED = "ENTRIES_BLOCKED"  # risk-reducing orders still allowed
    HALTED = "HALTED"  # emergency stop: nothing new; only explicit human-approved exits


@dataclass
class PortfolioState:
    equity: float
    balance: float
    day_start_equity: float
    peak_equity: float
    positions: list[dict]  # {symbol, units(signed), avg_price, strategy_id}
    account_ccy: str = "USD"


@dataclass
class MarketState:
    mids: dict[str, float]
    spreads_pips: dict[str, float] = field(default_factory=dict)
    returns: pd.DataFrame | None = None  # daily simple returns history for VaR / correlation
    ts: datetime | None = None


@dataclass
class _StrategyTrack:
    consecutive_losses: int = 0
    pnl: float = 0.0
    peak: float = 0.0
    suspended: bool = False
    reason: str = ""


ShutdownHook = Callable[[str], Awaitable[None] | None]


class RiskEngine:
    def __init__(self, limits: RiskLimits, signer: DecisionSigner, repo: Repository | None = None, audit: AuditTrail | None = None,
                 bus: EventBus | None = None) -> None:
        self.limits = limits
        self.signer = signer
        self.repo, self.audit, self.bus = repo, audit, bus
        self.state = RiskState.NORMAL
        self.state_reason = ""
        self.strategies: dict[str, _StrategyTrack] = {}
        self.incidents: list[dict] = []
        self._reconcile_hook: ShutdownHook | None = None
        self._cancel_entries_hook: ShutdownHook | None = None
        self._flatten_hook: ShutdownHook | None = None
        self._day: date | None = None

    # ------------------------------------------------------------------ wiring
    def set_hooks(self, reconcile: ShutdownHook | None = None, cancel_entries: ShutdownHook | None = None, flatten: ShutdownHook | None = None) -> None:
        self._reconcile_hook, self._cancel_entries_hook, self._flatten_hook = reconcile, cancel_entries, flatten

    @property
    def entries_blocked(self) -> bool:
        return self.state is not RiskState.NORMAL

    # ------------------------------------------------------------------ pre-trade
    def pre_trade(self, intent: OrderIntent, pf: PortfolioState, mk: MarketState) -> RiskDecision:
        L = self.limits
        inst = REGISTRY.get(intent.symbol)
        checks: list[RiskCheck] = []
        units = float(intent.units)
        cur = sum(p["units"] for p in pf.positions if p["symbol"] == intent.symbol)
        signed = units * intent.side.sign
        reduces = cur != 0 and (cur > 0) != (signed > 0) and abs(signed) <= abs(cur) + 1e-9
        risk_reducing = intent.reduce_only or reduces

        def add(name: str, ok: bool, value=None, limit=None, msg: str = "") -> None:
            checks.append(RiskCheck(name=name, passed=bool(ok), value=value, limit=limit, message=msg))

        add("risk_state", self.state is RiskState.NORMAL or (risk_reducing and self.state is RiskState.ENTRIES_BLOCKED),
            self.state.value, "NORMAL", self.state_reason)
        tr = self.strategies.get(intent.strategy_id)
        add("strategy_active", risk_reducing or not (tr and tr.suspended), "suspended" if tr and tr.suspended else "active", "active", tr.reason if tr else "")

        px = intent.reference_price or mk.mids.get(intent.symbol)
        if px is None:
            add("market_data", False, None, None, "no price for symbol")
            return self._finish(intent, checks, 0.0)
        fx = conversion_rate(inst.quote, pf.account_ccy, mk.mids)
        if not risk_reducing:
            sp = mk.spreads_pips.get(intent.symbol)
            if sp is not None:
                add("spread", sp <= L.spread_cap(intent.symbol), round(sp, 2), L.spread_cap(intent.symbol), "spread too wide")
            # stop / risk per trade (auto-downsizes to the limit rather than rejecting outright)
            if intent.stop_loss is None:
                add("stop_loss_present", not L.require_stop_loss, None, "required", "every entry must carry a stop-loss")
            else:
                dist = abs(px - intent.stop_loss)
                wrong = (intent.side.sign > 0 and intent.stop_loss >= px) or (intent.side.sign < 0 and intent.stop_loss <= px)
                add("stop_side", not wrong, intent.stop_loss, px, "stop-loss on the wrong side of the price")
                max_loss = pf.equity * L.max_risk_per_trade_pct / 100
                loss = units * dist * fx
                if loss > max_loss * (1 + 1e-9) and dist > 0:  # tolerance: ignore float noise
                    units = max_loss / (dist * fx)
                    add("risk_per_trade", True, round(loss, 2), round(max_loss, 2), f"downsized to {units:.0f} units to respect max risk per trade")
                else:
                    add("risk_per_trade", True, round(loss, 2), round(max_loss, 2))
                if intent.take_profit is not None and dist > 0:
                    rr = abs(intent.take_profit - px) / dist
                    add("reward_risk", rr >= L.min_reward_risk, round(rr, 2), L.min_reward_risk)
            units = min(units, L.max_units_per_order)
            notional = units * px * fx
            add("position_notional", notional <= L.max_position_notional_x_equity * pf.equity, round(notional, 2),
                round(L.max_position_notional_x_equity * pf.equity, 2))
            n_open = len({p["symbol"] for p in pf.positions if p["units"] != 0})
            add("max_open_positions", cur != 0 or n_open < L.max_open_positions, n_open, L.max_open_positions)
            # post-trade exposures
            post = [*pf.positions, {"symbol": intent.symbol, "units": units * intent.side.sign, "avg_price": px, "strategy_id": intent.strategy_id}]
            gross = position_notionals(post, mk.mids, pf.account_ccy).abs().sum()
            add("gross_exposure", gross <= L.max_gross_exposure_x_equity * pf.equity, round(gross, 2), round(L.max_gross_exposure_x_equity * pf.equity, 2))
            ce = currency_exposure(post, mk.mids, pf.account_ccy).abs()
            worst = ce.idxmax() if len(ce) else None
            add("currency_exposure", (ce.max() if len(ce) else 0) <= L.max_currency_exposure_x_equity * pf.equity,
                f"{worst}:{ce.max():.0f}" if worst else None, round(L.max_currency_exposure_x_equity * pf.equity, 2))
            corr = mk.returns.tail(120).corr() if mk.returns is not None and len(mk.returns) > 30 else None
            ncorr = correlated_count(intent.symbol, intent.side.sign, pf.positions, corr, L.correlation_threshold)
            add("correlated_positions", ncorr < L.max_correlated_positions, ncorr, L.max_correlated_positions,
                "too many positions expressing the same correlated bet")
            dl = (pf.equity / pf.day_start_equity - 1) * 100 if pf.day_start_equity else 0
            add("daily_loss", dl > -L.max_daily_loss_pct, round(dl, 3), -L.max_daily_loss_pct)
            dd = (pf.equity / pf.peak_equity - 1) * 100 if pf.peak_equity else 0
            add("drawdown", dd > -L.max_drawdown_pct, round(dd, 3), -L.max_drawdown_pct)
            if mk.returns is not None and len(mk.returns) > 60:
                v = var_cvar(position_notionals(post, mk.mids, pf.account_ccy), mk.returns.tail(500), 0.99)
                vp = v["var"] / pf.equity * 100
                add("var_99", vp <= L.max_var_99_pct, round(vp, 3), L.max_var_99_pct, "post-trade 1-day 99% VaR")
        else:
            add("risk_reducing", True, msg="order reduces existing exposure: allowed even when entries are blocked")
        units = float(int(units + 1e-6))
        if units < inst.min_units:
            add("min_units", False, units, inst.min_units, "size after risk adjustment below minimum")
        return self._finish(intent, checks, units)

    def _finish(self, intent: OrderIntent, checks: list[RiskCheck], units: float) -> RiskDecision:
        approved = all(c.passed for c in checks)
        d = RiskDecision(intent_id=intent.intent_id, intent_hash=intent.content_hash(), approved=approved,
                         approved_units=units if approved else 0.0, checks=checks,
                         reasons=[f"{c.name}: {c.message or 'failed'} (value={c.value}, limit={c.limit})" for c in checks if not c.passed])
        self.signer.sign(d)
        if self.repo:
            self.repo.save_risk_decision(d)
        if self.audit:
            self.audit.record("risk_decision", {"intent": intent.model_dump(mode="json"), "decision": d.model_dump(mode="json", exclude={"signature"})},
                              entity_id=d.decision_id, correlation_id=intent.signal_id or intent.intent_id)
        return d

    # ------------------------------------------------------------------ surveillance
    async def monitor(self, pf: PortfolioState, mk: MarketState) -> list[dict]:
        L = self.limits
        today = (mk.ts or utcnow()).date()
        if self._day != today:
            self._day = today
            if self.state is RiskState.ENTRIES_BLOCKED and self.state_reason.startswith("daily_loss"):
                await self._set_state(RiskState.NORMAL, "new trading day: daily loss limit reset")
        breaches = []
        dl = (pf.equity / pf.day_start_equity - 1) * 100 if pf.day_start_equity else 0
        if dl <= -L.max_daily_loss_pct:
            breaches.append(("daily_loss", dl, -L.max_daily_loss_pct, RiskState.ENTRIES_BLOCKED, "CRITICAL"))
        dd = (pf.equity / pf.peak_equity - 1) * 100 if pf.peak_equity else 0
        if dd <= -L.max_drawdown_pct:
            breaches.append(("max_drawdown", dd, -L.max_drawdown_pct, RiskState.HALTED, "CRITICAL"))
        if pf.positions:
            gross = position_notionals(pf.positions, mk.mids, pf.account_ccy).abs().sum()
            if gross > L.max_gross_exposure_x_equity * pf.equity * 1.05:
                breaches.append(("gross_exposure", gross, L.max_gross_exposure_x_equity * pf.equity, RiskState.ENTRIES_BLOCKED, "WARNING"))
            if mk.returns is not None and len(mk.returns) > 60:
                v = var_cvar(position_notionals(pf.positions, mk.mids, pf.account_ccy), mk.returns.tail(500), 0.99)["var"] / pf.equity * 100
                if v > L.max_var_99_pct * 1.1:
                    breaches.append(("var_99", v, L.max_var_99_pct, RiskState.ENTRIES_BLOCKED, "WARNING"))
        out = []
        for name, val, lim, state, sev in breaches:
            out.append(await self.breach(name, val, lim, state, sev, {"equity": pf.equity, "positions": len(pf.positions)}))
        return out

    async def breach(self, name: str, value: float | None, limit: float | None, state: RiskState, severity: str, details: dict | None = None) -> dict:
        """Predefined breach procedure (order matters and is tested)."""
        already = self.state_reason.startswith(name) and self.state in (state, RiskState.HALTED)
        steps = []
        # 1. block new entries
        if not already:
            detail = f" ({value:.3f} vs {limit})" if value is not None else (f" ({(details or {}).get('reason')})" if details else "")
            await self._set_state(state if self.state is not RiskState.HALTED else RiskState.HALTED, f"{name} breached{detail}")
        steps.append("entries_blocked")
        incident = {"incident_id": new_id("inc"), "ts": utcnow(), "severity": severity, "limit_name": name,
                    "value": float(value) if value is not None else None, "limit_value": float(limit) if limit is not None else None,
                    "action": "", "details": details or {}, "resolved": False}
        if already:
            incident["action"] = "repeat_breach_suppressed"
            return incident
        # 2. alert
        if self.bus:
            await self.bus.publish("risk.alerts", {"type": "LIMIT_BREACH", "limit": name, "value": value, "limit_value": limit,
                                                   "severity": severity, "state": self.state.value})
        steps.append("alert_sent")
        # 3. record
        self.incidents.append(incident)
        steps.append("incident_recorded")
        # 4. reconcile
        if self._reconcile_hook:
            r = self._reconcile_hook(name)
            if hasattr(r, "__await__"):
                await r
            steps.append("positions_reconciled")
        # 5. safe shutdown procedure
        if self._cancel_entries_hook:
            r = self._cancel_entries_hook(name)
            if hasattr(r, "__await__"):
                await r
            steps.append("pending_entries_cancelled")
        if self.limits.liquidation_policy == "flatten" and self.limits.liquidation_policy_tested and self._flatten_hook and state is RiskState.HALTED:
            r = self._flatten_hook(name)
            if hasattr(r, "__await__"):
                await r
            steps.append("positions_flattened(policy=flatten,tested)")
        else:
            steps.append("positions_held_with_protective_stops(policy=hold)")
        incident["action"] = " > ".join(steps)
        if self.repo:
            self.repo.save_incident(incident)
        if self.audit:
            self.audit.record("risk_incident", incident, entity_id=incident["incident_id"])
        log.warning("RISK BREACH %s: %s", name, incident["action"])
        return incident

    async def _set_state(self, st: RiskState, reason: str) -> None:
        self.state, self.state_reason = st, reason
        if self.bus:
            await self.bus.publish("risk.state", {"state": st.value, "reason": reason})
        if self.audit:
            self.audit.record("risk_state", {"state": st.value, "reason": reason})

    async def emergency_stop(self, reason: str = "manual emergency stop") -> dict:
        return await self.breach("emergency_stop", None, None, RiskState.HALTED, "CRITICAL", {"reason": reason})

    async def reset(self, operator: str, reason: str) -> None:
        """Human-only: return to NORMAL after a breach has been reviewed."""
        await self._set_state(RiskState.NORMAL, f"reset by {operator}: {reason}")

    # ------------------------------------------------------------------ strategy level
    def on_trade_closed(self, t: ClosedTrade, equity: float) -> None:
        tr = self.strategies.setdefault(t.strategy_id, _StrategyTrack())
        tr.pnl += t.net_pnl
        tr.peak = max(tr.peak, tr.pnl)
        tr.consecutive_losses = tr.consecutive_losses + 1 if t.net_pnl <= 0 else 0
        SL = self.limits.strategy
        dd_pct = (tr.peak - tr.pnl) / equity * 100 if equity else 0
        if tr.consecutive_losses >= SL.max_consecutive_losses:
            tr.suspended, tr.reason = True, f"{tr.consecutive_losses} consecutive losses"
        elif dd_pct >= SL.max_strategy_drawdown_pct:
            tr.suspended, tr.reason = True, f"strategy drawdown {dd_pct:.2f}% of equity"
        if tr.suspended and self.audit:
            self.audit.record("strategy_suspended", {"strategy_id": t.strategy_id, "reason": tr.reason})

    def snapshot(self, pf: PortfolioState, mk: MarketState) -> dict:
        """Everything the risk dashboard / daily risk report needs."""
        notion = position_notionals(pf.positions, mk.mids, pf.account_ccy) if pf.positions else pd.Series(dtype=float)
        out = {
            "ts": str(mk.ts or utcnow()), "state": self.state.value, "state_reason": self.state_reason,
            "equity": pf.equity, "daily_pnl_pct": (pf.equity / pf.day_start_equity - 1) * 100 if pf.day_start_equity else 0,
            "drawdown_pct": (pf.equity / pf.peak_equity - 1) * 100 if pf.peak_equity else 0,
            "gross_exposure": float(notion.abs().sum()), "net_exposure_by_symbol": notion.round(2).to_dict(),
            "currency_exposure": currency_exposure(pf.positions, mk.mids, pf.account_ccy).round(2).to_dict() if pf.positions else {},
            "limits": self.limits.model_dump(), "limits_fingerprint": self.limits.fingerprint(),
            "strategies": {k: vars(v) for k, v in self.strategies.items()},
            "incidents": self.incidents[-20:],
        }
        if mk.returns is not None and len(notion) and len(mk.returns) > 60:
            R = mk.returns.tail(500)
            out["var"] = {m: var_cvar(notion, R, 0.99, m) for m in ("historical", "parametric", "monte_carlo")}
            out["var_95"] = var_cvar(notion, R, 0.95, "historical")
            out["correlation"] = R[[c for c in notion.index if c in R.columns]].tail(120).corr().round(3).to_dict()
        return out
