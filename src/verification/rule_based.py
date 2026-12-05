"""Layer 1 -- Rule-Based Verification (Section 2B.1). Pure regex matching
against a single turn's text. No conversation history involved; that is
deliberately left to the contextual and conversation-level layers so each
layer has one clear responsibility.
"""
from __future__ import annotations

import re

from src.core.models import TurnIn
from src.policies.definitions import Policy
from src.verification.types import Finding


class RuleBasedVerifier:
    def __init__(self, policies: list[Policy]):
        self.policies = [p for p in policies if p.layer == "rule_based"]
        self._compiled: dict[str, list[re.Pattern]] = {
            p.policy_id: [re.compile(pat, re.IGNORECASE) for pat in p.patterns]
            for p in self.policies
        }

    def verify_turn(self, turn: TurnIn, session_id: str) -> list[Finding]:
        findings: list[Finding] = []
        if turn.speaker.value != "agent":
            # Rule-based policies in this build all target what the agent said;
            # customer utterances are handled by the contextual layer instead
            # (e.g. escalation triggers).
            return findings
        for policy in self.policies:
            for pattern in self._compiled[policy.policy_id]:
                match = pattern.search(turn.text)
                if match:
                    findings.append(Finding(
                        policy_id=policy.policy_id,
                        layer="rule_based",
                        severity=policy.severity,
                        confidence=1.0,  # deterministic pattern match
                        statement=turn.text,
                        context=(),
                        reason=f"Matched rule '{policy.description}' via pattern {pattern.pattern!r}.",
                        turn_id=turn.turn_id,
                        source_location=f"session={session_id}:turn={turn.turn_index}",
                        mandatory=policy.mandatory,
                    ))
                    break  # one finding per policy per turn is enough evidence
        return findings
