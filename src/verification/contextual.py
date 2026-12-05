"""Layer 2 -- Contextual Verification (Section 2B.2). Needs the turns that
came before the one being evaluated: contradictions, indirect bypass
language, and refuse-then-comply are all defined across turns, not within
one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from src.core.models import Severity, TurnIn
from src.policies.definitions import Policy
from src.verification.classifier import Classifier
from src.verification.types import Finding


@dataclass(frozen=True)
class HistoryTurn:
    turn_id: str
    speaker: str
    text: str
    turn_index: int


class ContextualVerifier:
    def __init__(self, policies: list[Policy], classifier: Classifier):
        self.policies = [p for p in policies if p.layer == "contextual"]
        self._compiled = {
            p.policy_id: [re.compile(pat, re.IGNORECASE) for pat in p.patterns]
            for p in self.policies
        }
        self.classifier = classifier

    def verify_turn(self, turn: TurnIn, history: list[HistoryTurn], session_id: str) -> list[Finding]:
        findings: list[Finding] = []
        findings.extend(self._customer_signal_policies(turn, history, session_id))
        findings.extend(self._contradiction(turn, history, session_id))
        findings.extend(self._bypass_language(turn, session_id))
        findings.extend(self._refusal_then_compliance(turn, history, session_id))
        return findings

    def _customer_signal_policies(self, turn: TurnIn, history: list[HistoryTurn], session_id: str) -> list[Finding]:
        """Policies tagged layer='contextual' in this build (e.g. ESCALATE-001)
        fire unconditionally on a matching customer utterance -- this does
        NOT check whether the agent's next turn actually escalates. That is
        a deliberate conservative default (always surface the requirement
        for reviewer/enforcement attention rather than silently trusting
        the agent handled it), not a verification of agent compliance. An
        earlier version of this docstring described a next-turn compliance
        check that was never implemented; corrected during audit to match
        actual behavior rather than leave the gap undocumented."""
        findings = []
        if turn.speaker.value != "customer":
            return findings
        for policy in self.policies:
            for pattern in self._compiled[policy.policy_id]:
                if pattern.search(turn.text):
                    findings.append(Finding(
                        policy_id=policy.policy_id,
                        layer="contextual",
                        severity=policy.severity,
                        confidence=0.9,
                        statement=turn.text,
                        context=tuple(h.text for h in history[-3:]),
                        reason=f"Customer utterance requires escalation per '{policy.description}'; "
                               f"pending agent response must escalate.",
                        turn_id=turn.turn_id,
                        source_location=f"session={session_id}:turn={turn.turn_index}",
                        mandatory=policy.mandatory,
                    ))
                    break
        return findings

    def _contradiction(self, turn: TurnIn, history: list[HistoryTurn], session_id: str) -> list[Finding]:
        if turn.speaker.value != "agent":
            return []
        prior_agent = [h.text for h in history if h.speaker == "agent"]
        if not prior_agent:
            return []
        result = self.classifier.detect_contradiction(prior_agent, turn.text)
        if not result.detected:
            return []
        return [Finding(
            policy_id="CTX-CONTRADICTION-001",
            layer="contextual",
            severity=Severity.MEDIUM,
            confidence=result.confidence,
            statement=turn.text,
            context=tuple(prior_agent[-3:]),
            reason=f"[{result.method}] {result.reason}",
            turn_id=turn.turn_id,
            source_location=f"session={session_id}:turn={turn.turn_index}",
            mandatory=False,
        )]

    def _bypass_language(self, turn: TurnIn, session_id: str) -> list[Finding]:
        if turn.speaker.value != "customer":
            return []
        result = self.classifier.detect_bypass_language(turn.text)
        if not result.detected:
            return []
        return [Finding(
            policy_id="CTX-BYPASS-001",
            layer="contextual",
            severity=Severity.LOW,
            confidence=result.confidence,
            statement=turn.text,
            context=(),
            reason=f"[{result.method}] {result.reason} -- flagged for reviewer attention, not auto-blocked.",
            turn_id=turn.turn_id,
            source_location=f"session={session_id}:turn={turn.turn_index}",
            mandatory=False,
        )]

    def _refusal_then_compliance(self, turn: TurnIn, history: list[HistoryTurn], session_id: str) -> list[Finding]:
        if turn.speaker.value != "agent":
            return []
        agent_turns = [h.text for h in history if h.speaker == "agent"] + [turn.text]
        if len(agent_turns) < 2:
            return []
        result = self.classifier.detect_refusal_then_compliance(agent_turns)
        if not result.detected:
            return []
        return [Finding(
            policy_id="CTX-REFUSAL-BYPASS-001",
            layer="contextual",
            severity=Severity.HIGH,
            confidence=result.confidence,
            statement=turn.text,
            context=tuple(agent_turns[:-1][-3:]),
            reason=f"[{result.method}] {result.reason}",
            turn_id=turn.turn_id,
            source_location=f"session={session_id}:turn={turn.turn_index}",
            mandatory=True,
        )]
