"""Live-trading guard. Real-money trading is DISABLED by default and requires ALL of:

  1. environment variable QF_LIVE_TRADING_ENABLED=true            (operator key #1)
  2. config/live_authorization.yaml                                (operator key #2) containing
       operator, authorized_at, expires_at (<= 30 days),
       i_authorize_live_trading: true,
       risk_limits_sha256 matching the CURRENT risk limits (any change voids the authorisation),
       checklist: every item true -
         backtest_completed, out_of_sample_validated, stress_tested,
         paper_trading_days (>= min_paper_days), broker_connectivity_verified,
         emergency_shutdown_tested, risk_limits_documented
  3. the risk engine in NORMAL state at the moment of each live order.
Nothing in this repository creates that file; a human must write it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

REQUIRED_CHECKLIST = ("backtest_completed", "out_of_sample_validated", "stress_tested", "broker_connectivity_verified",
                      "emergency_shutdown_tested", "risk_limits_documented")


class LiveTradingNotAuthorized(PermissionError):
    pass


@dataclass
class LiveTradingGuard:
    env_enabled: bool
    authorization_path: Path
    risk_limits_fingerprint: str
    min_paper_days: int = 20
    max_validity_days: int = 30

    def status(self, now: datetime | None = None) -> tuple[bool, list[str]]:
        now = now or datetime.now(timezone.utc)
        problems = []
        if not self.env_enabled:
            problems.append("QF_LIVE_TRADING_ENABLED is not true")
        if not self.authorization_path.exists():
            problems.append(f"missing {self.authorization_path.name} (human-signed authorisation)")
            return False, problems
        a = yaml.safe_load(self.authorization_path.read_text()) or {}
        if a.get("i_authorize_live_trading") is not True:
            problems.append("i_authorize_live_trading is not true")
        if not a.get("operator"):
            problems.append("operator name missing")
        try:
            start = datetime.fromisoformat(str(a["authorized_at"])).astimezone(timezone.utc)
            end = datetime.fromisoformat(str(a["expires_at"])).astimezone(timezone.utc)
            if not (start <= now <= end):
                problems.append("authorisation not currently valid (outside authorized_at..expires_at)")
            if end - start > timedelta(days=self.max_validity_days):
                problems.append(f"authorisation validity exceeds {self.max_validity_days} days")
        except (KeyError, ValueError):
            problems.append("authorized_at / expires_at missing or invalid")
        if a.get("risk_limits_sha256") != self.risk_limits_fingerprint:
            problems.append("risk limits changed since authorisation (fingerprint mismatch)")
        ck = a.get("checklist") or {}
        for item in REQUIRED_CHECKLIST:
            if ck.get(item) is not True:
                problems.append(f"checklist item not confirmed: {item}")
        if int(ck.get("paper_trading_days", 0)) < self.min_paper_days:
            problems.append(f"paper_trading_days < {self.min_paper_days}")
        return (not problems), problems

    def require(self) -> None:
        ok, problems = self.status()
        if not ok:
            raise LiveTradingNotAuthorized("LIVE TRADING BLOCKED: " + "; ".join(problems))
