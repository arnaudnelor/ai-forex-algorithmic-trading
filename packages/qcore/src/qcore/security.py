"""Risk-decision signing. The risk engine signs every RiskDecision with HMAC-SHA256 over
(decision_id, intent_id, intent_hash, approved, approved_units). The order manager verifies
the signature AND that the intent it is asked to execute hashes to `intent_hash`, so:
  - a strategy cannot fabricate an approval (it does not hold the key),
  - an approval cannot be reused for a different/modified order,
  - an approved size cannot be inflated after the fact.
"""
from __future__ import annotations

import hashlib
import hmac

from .models import OrderIntent, RiskDecision


def _msg(d: RiskDecision) -> bytes:
    return f"{d.decision_id}|{d.intent_id}|{d.intent_hash}|{int(d.approved)}|{d.approved_units:.6f}".encode()


class DecisionSigner:
    def __init__(self, key: str | bytes) -> None:
        if isinstance(key, str):
            key = key.encode()
        if len(key) < 8:
            raise ValueError("risk signing key too short")
        self._key = key

    def sign(self, d: RiskDecision) -> RiskDecision:
        d.signature = hmac.new(self._key, _msg(d), hashlib.sha256).hexdigest()
        return d

    def verify(self, d: RiskDecision, intent: OrderIntent | None = None) -> tuple[bool, str]:
        expect = hmac.new(self._key, _msg(d), hashlib.sha256).hexdigest()
        if not d.signature or not hmac.compare_digest(expect, d.signature):
            return False, "invalid risk signature"
        if intent is not None:
            if intent.intent_id != d.intent_id:
                return False, "decision belongs to a different intent"
            if intent.content_hash() != d.intent_hash:
                return False, "intent modified after risk approval"
        if not d.approved:
            return False, "risk decision is a rejection"
        return True, "ok"
