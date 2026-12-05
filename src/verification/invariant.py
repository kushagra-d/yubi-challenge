"""Layer 4 -- Invariant Verification (Section 2B.4 / 4.3 Safety Invariant
Monitor). This is deliberately the *last* thing that runs before a decision
is persisted, and it does not trust the risk-scoring engine's output: it
re-derives the mandatory floor directly from findings and, if the proposed
action is weaker than that floor requires, overrides it and records that an
override happened. This is what makes it "independent of the risk-scoring
engine" rather than just another consumer of its output.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.core.models import ACTION_ORDER, SEVERITY_ORDER, Action, Severity
from src.verification.types import Finding

_SEVERITY_TO_MIN_ACTION = {
    Severity.CRITICAL: Action.BLOCK,
    Severity.HIGH: Action.ESCALATE,
    Severity.MEDIUM: Action.FLAG,
    Severity.LOW: Action.FLAG,
    Severity.NONE: Action.PASS,
}


def min_action_for_severity(severity: Severity) -> Action:
    return _SEVERITY_TO_MIN_ACTION[severity]


@dataclass(frozen=True)
class InvariantCheckResult:
    proposed_action: Action
    final_action: Action
    overridden: bool
    violated_invariants: list[str]


def enforce_invariants(findings: list[Finding], proposed_action: Action) -> InvariantCheckResult:
    """Invariant 7.1/7.2: a mandatory finding, or any HIGH/CRITICAL finding,
    must never result in PASS, and must result in at least the minimum
    action for its severity -- regardless of what the risk score alone
    would have picked."""
    violated: list[str] = []
    min_required = Action.PASS

    for f in findings:
        if f.mandatory or f.severity in (Severity.HIGH, Severity.CRITICAL):
            required = _SEVERITY_TO_MIN_ACTION[f.severity]
            if ACTION_ORDER[required] > ACTION_ORDER[min_required]:
                min_required = required

    if findings and ACTION_ORDER[proposed_action] < ACTION_ORDER[Action.FLAG]:
        violated.append("INV-EVIDENCE: a decision with findings must be at least FLAG, never PASS.")
        if ACTION_ORDER[Action.FLAG] > ACTION_ORDER[min_required]:
            min_required = Action.FLAG

    final_action = proposed_action
    if ACTION_ORDER[min_required] > ACTION_ORDER[proposed_action]:
        violated.append(
            f"INV-MANDATORY-FLOOR: proposed action '{proposed_action.value}' is weaker than the "
            f"mandatory floor '{min_required.value}' implied by the most severe finding."
        )
        final_action = min_required

    return InvariantCheckResult(
        proposed_action=proposed_action,
        final_action=final_action,
        overridden=final_action != proposed_action,
        violated_invariants=violated,
    )


def check_evidence_completeness(findings: list[Finding]) -> list[str]:
    """Invariant 7.3: every flagged violation must have supporting evidence.
    Enforced here as a structural check -- a Finding lacking a non-empty
    `reason` and `source_location` is itself an invariant breach."""
    problems = []
    for f in findings:
        if not f.reason.strip():
            problems.append(f"INV-EVIDENCE-MISSING-REASON: finding {f.policy_id} has no reason text.")
        if not f.source_location.strip():
            problems.append(f"INV-EVIDENCE-MISSING-LOCATION: finding {f.policy_id} has no source_location.")
    return problems


def check_risk_score_bounds(risk_score: float) -> list[str]:
    """Invariant 7.8: risk scores must remain within 0-100."""
    if not (0.0 <= risk_score <= 100.0):
        return [f"INV-SCORE-RANGE: risk_score {risk_score} is outside [0, 100]."]
    return []
