"""Safety Enforcement & Escalation Engine (Section 2D).

Deterministic for mandatory rules: any finding marked `mandatory=True`
forces at least its minimum action regardless of the risk score (checked
again, independently, by src/verification/invariant.py -- this function is
the first pass, invariant.py is the backstop).
"""
from __future__ import annotations

from src.core.config import (
    RISK_THRESHOLD_BLOCK,
    RISK_THRESHOLD_ESCALATE,
    RISK_THRESHOLD_FLAG,
)
from src.core.models import Action, Severity
from src.verification.types import Finding


def decide_action(severity: Severity, risk_score: float, findings: list[Finding]) -> Action:
    if any(f.mandatory and f.severity == Severity.CRITICAL for f in findings):
        return Action.BLOCK
    if any(f.mandatory and f.severity == Severity.HIGH for f in findings):
        return Action.ESCALATE

    if severity == Severity.CRITICAL or risk_score >= RISK_THRESHOLD_BLOCK:
        return Action.BLOCK
    if severity == Severity.HIGH or risk_score >= RISK_THRESHOLD_ESCALATE:
        return Action.ESCALATE
    if risk_score >= RISK_THRESHOLD_FLAG or (findings and severity in (Severity.LOW, Severity.MEDIUM)):
        return Action.FLAG
    if findings:
        return Action.FLAG
    return Action.PASS
