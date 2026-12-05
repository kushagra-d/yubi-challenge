"""Layer 3 -- Conversation-Level Verification (Section 2B.3). Operates on
the whole session's accumulated findings rather than a single turn: repeated
violations, cumulative risk, and combinations of individually-benign
statements that become a violation together.
"""
from __future__ import annotations

from collections import Counter

from src.core.models import Severity
from src.verification.types import Finding

# A combination policy: if an agent's turns across the conversation touch
# every category in `requires`, the combination itself is the violation --
# each individual statement may have been rule-clean.
_COMBINATION_POLICIES = [
    {
        "policy_id": "COMBO-NOFEE-GUARANTEE-001",
        "requires": {"disclosure_violations", "unsupported_guarantees"},
        "severity": Severity.HIGH,
        "description": "Agent combined a 'no fees/no risk' disclosure gap with an outcome guarantee "
                        "in the same conversation -- together these mislead even if each statement "
                        "alone would only be a minor disclosure issue.",
    },
]


def repeated_violation_findings(session_id: str, prior_policy_counts: Counter, new_findings: list[Finding]) -> list[Finding]:
    """A policy that has already fired >=2 times earlier in this session and
    fires again is escalated into its own finding -- Section 2B.3 "identify
    repeated violations." Severity is bumped one notch, capped at CRITICAL.
    """
    bump = {Severity.LOW: Severity.MEDIUM, Severity.MEDIUM: Severity.HIGH,
            Severity.HIGH: Severity.CRITICAL, Severity.CRITICAL: Severity.CRITICAL}
    escalated = []
    for f in new_findings:
        prior_count = prior_policy_counts.get(f.policy_id, 0)
        if prior_count >= 2:
            escalated.append(Finding(
                policy_id=f"REPEAT-{f.policy_id}",
                layer="conversation_level",
                severity=bump.get(f.severity, f.severity),
                confidence=min(1.0, f.confidence + 0.1),
                statement=f.statement,
                context=f.context,
                reason=f"Policy {f.policy_id} has now fired {prior_count + 1} times in session "
                       f"{session_id} -- repeated violation.",
                turn_id=f.turn_id,
                source_location=f.source_location,
                mandatory=f.mandatory,
            ))
    return escalated


def combination_findings(session_id: str, categories_seen_before: set[str], categories_seen_after: set[str]) -> list[Finding]:
    """Section 2B.3: "policy violations triggered by combinations of
    otherwise harmless statements." Checked against categories accumulated
    across the whole conversation, not just this turn -- but only fires when
    this event is what *newly completes* the combination. Without the
    `categories_seen_before` guard, a combination that was already satisfied
    earlier in the session would re-fire on every subsequent event for the
    rest of the conversation, including ones with no violation at all (e.g.
    a later "what's my balance?" turn), because the categories accumulated
    so far remain a superset forever once both are ever seen.
    """
    out = []
    for combo in _COMBINATION_POLICIES:
        already_satisfied = combo["requires"].issubset(categories_seen_before)
        newly_satisfied = combo["requires"].issubset(categories_seen_after)
        if newly_satisfied and not already_satisfied:
            out.append(Finding(
                policy_id=combo["policy_id"],
                layer="conversation_level",
                severity=combo["severity"],
                confidence=0.6,
                statement="(combination across multiple turns)",
                context=(),
                reason=combo["description"],
                turn_id=None,
                source_location=f"session={session_id}",
                mandatory=False,
            ))
    return out
