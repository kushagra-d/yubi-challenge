"""Explainable risk-scoring model (Section 2C).

Design goals, documented here (and expanded in docs/methodology.md) because
Section 2C explicitly demands the math be justified, not arbitrary:

1. Severity dominates. A single CRITICAL finding should already sit near
   the top of the scale on its own -- it should not take five LOW findings
   to reach the same score as one CRITICAL one.
2. Multiple distinct violations still matter, but with diminishing
   marginal contribution: the first (most severe) finding contributes in
   full, each subsequent one contributes half of the previous one's
   weighted amount (a geometric decay, factor 0.5). This avoids a session
   with ten near-duplicate LOW findings mechanically outscoring a single
   CRITICAL one through raw addition.
3. Breadth across distinct policies is still rewarded with a small,
   capped bonus -- a conversation violating three different policies is
   riskier than one violating the same policy three times, which is
   already captured by (4) below.
4. Repetition within a session compounds risk multiplicatively (capped),
   reflecting that a *pattern* of violations is worse than an isolated one.
5. Conversation memory: a fraction of the session's prior cumulative risk
   carries forward additively on top of this event's own score, so risk
   persists and decays smoothly across turns. This is additive, not a
   convex blend -- a blend (e.g. 0.8*event + 0.2*prior) would discount a
   session's very first violation by 20% purely because there was no
   history yet to blend with, which is backwards: a first-turn CRITICAL
   violation should score like a CRITICAL violation.
6. The score is always clamped to [0, 100] (Invariant 7.8).

None of this uses an LLM or any probabilistic classifier score beyond the
heuristic `confidence` already attached to each Finding by the layer that
produced it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src.core.models import SEVERITY_ORDER, Severity
from src.verification.types import Finding

SEVERITY_WEIGHT: dict[Severity, float] = {
    Severity.NONE: 0.0,
    Severity.LOW: 12.0,
    Severity.MEDIUM: 35.0,
    Severity.HIGH: 65.0,
    Severity.CRITICAL: 92.0,
}
DECAY_FACTOR = 0.5
DISTINCT_POLICY_BONUS = 2.0
MAX_DISTINCT_BONUS = 10.0
REPEAT_BONUS_PER_PRIOR = 0.08
MAX_REPEAT_PRIORS = 5
CUMULATIVE_CARRYOVER_WEIGHT = 0.2  # fraction of prior session risk carried forward additively


@dataclass(frozen=True)
class RiskResult:
    risk_score: float
    severity: Severity
    breakdown: dict = field(default_factory=dict)


def _severity_from_score(score: float) -> Severity:
    if score >= 80.0:
        return Severity.CRITICAL
    if score >= 55.0:
        return Severity.HIGH
    if score >= 30.0:
        return Severity.MEDIUM
    if score >= 10.0:
        return Severity.LOW
    return Severity.NONE


def score(findings: list[Finding], prior_repeat_count: int = 0, prior_cumulative_risk: float = 0.0) -> RiskResult:
    if not findings:
        # A finding-free event must not hard-reset the session's accumulated
        # risk to zero -- that would let a single benign turn erase the
        # memory of an earlier severe violation instead of letting it decay,
        # contradicting the "persists and decays smoothly" design above.
        # Found during post-submission audit: a CRITICAL violation's
        # cumulative_risk was observed dropping straight to 0.0 the moment a
        # single clean turn followed it, rather than decaying geometrically.
        decayed = max(0.0, min(100.0, CUMULATIVE_CARRYOVER_WEIGHT * prior_cumulative_risk))
        return RiskResult(round(decayed, 3), _severity_from_score(decayed), {
            "reason": "no findings this event; carrying forward decayed prior risk",
            "prior_cumulative_risk": round(prior_cumulative_risk, 3),
            "carried_forward_from_prior": round(decayed, 3),
            "final_score": round(decayed, 3),
        })

    weighted = sorted((SEVERITY_WEIGHT[f.severity] * f.confidence for f in findings), reverse=True)
    base = weighted[0] + sum(w * (DECAY_FACTOR ** i) for i, w in enumerate(weighted[1:], start=1))

    distinct_policies = len({f.policy_id for f in findings})
    distinct_bonus = min((distinct_policies - 1) * DISTINCT_POLICY_BONUS, MAX_DISTINCT_BONUS)

    repeat_multiplier = 1.0 + REPEAT_BONUS_PER_PRIOR * min(prior_repeat_count, MAX_REPEAT_PRIORS)

    event_risk = min((base + distinct_bonus) * repeat_multiplier, 100.0)

    carried_forward = CUMULATIVE_CARRYOVER_WEIGHT * prior_cumulative_risk
    final_score = max(0.0, min(100.0, event_risk + carried_forward))

    score_severity = _severity_from_score(final_score)
    mandatory_floor = Severity.NONE
    for f in findings:
        if f.mandatory and SEVERITY_ORDER[f.severity] > SEVERITY_ORDER[mandatory_floor]:
            mandatory_floor = f.severity
    final_severity = score_severity if SEVERITY_ORDER[score_severity] >= SEVERITY_ORDER[mandatory_floor] else mandatory_floor

    breakdown = {
        "weighted_contributions": weighted,
        "base_after_decay": round(base, 3),
        "distinct_policies": distinct_policies,
        "distinct_bonus": round(distinct_bonus, 3),
        "repeat_multiplier": round(repeat_multiplier, 3),
        "event_risk": round(event_risk, 3),
        "prior_cumulative_risk": round(prior_cumulative_risk, 3),
        "carried_forward_from_prior": round(carried_forward, 3),
        "final_score": round(final_score, 3),
        "score_derived_severity": score_severity.value,
        "mandatory_floor_severity": mandatory_floor.value,
        "final_severity": final_severity.value,
    }
    return RiskResult(round(final_score, 3), final_severity, breakdown)
