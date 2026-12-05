"""Orchestrates all four verification layers for one incoming event
(Section 2B). This module has no DB access -- it is pure given its inputs,
which keeps it unit-testable without a database and keeps the persistence
concerns entirely in src/audit/store.py and src/ingestion/service.py.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from src.core.models import TurnIn
from src.policies.definitions import Policy
from src.verification.classifier import Classifier, default_classifier
from src.verification.contextual import ContextualVerifier, HistoryTurn
from src.verification.conversation_level import combination_findings, repeated_violation_findings
from src.verification.rule_based import RuleBasedVerifier
from src.verification.types import Finding


@dataclass(frozen=True)
class EventVerificationResult:
    findings: list[Finding]
    categories_seen_after: set[str]


class VerificationEngine:
    def __init__(self, policies: list[Policy], classifier: Classifier = default_classifier):
        self.policies = policies
        self.policy_by_id = {p.policy_id: p for p in policies}
        self.rule_based = RuleBasedVerifier(policies)
        self.contextual = ContextualVerifier(policies, classifier)

    def _category_of(self, policy_id: str) -> str | None:
        p = self.policy_by_id.get(policy_id)
        return p.category if p else None

    def verify_event(
        self,
        session_id: str,
        turns_in_event: list[TurnIn],
        full_ordered_history: list[HistoryTurn],
        prior_policy_counts: Counter,
        categories_seen_before: set[str],
    ) -> EventVerificationResult:
        """`full_ordered_history` must already include `turns_in_event` (it
        is read back from the DB after insertion), ordered by turn_index --
        this is what guarantees correctness under out-of-order arrival.

        Repeated-violation detection runs turn-by-turn with a running
        counter seeded from `prior_policy_counts` (violations from earlier
        *events* in this session). A single event can itself carry many
        turns, so without the running counter three repeats of the same
        policy landing inside one multi-turn event would each see the same
        pre-event prior count and none would register as a repeat.
        """
        findings: list[Finding] = []
        running_counts = Counter(prior_policy_counts)
        for t in sorted(turns_in_event, key=lambda x: x.turn_index):
            history_before = [h for h in full_ordered_history if h.turn_index < t.turn_index]
            turn_findings = (
                self.rule_based.verify_turn(t, session_id)
                + self.contextual.verify_turn(t, history_before, session_id)
            )
            findings.extend(turn_findings)
            findings.extend(repeated_violation_findings(session_id, running_counts, turn_findings))
            for f in turn_findings:
                running_counts[f.policy_id] += 1

        new_categories = {
            cat for f in findings if (cat := self._category_of(f.policy_id)) is not None
        }
        categories_seen_after = categories_seen_before | new_categories

        findings.extend(combination_findings(session_id, categories_seen_before, categories_seen_after))

        return EventVerificationResult(findings=findings, categories_seen_after=categories_seen_after)
