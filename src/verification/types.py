from __future__ import annotations

from dataclasses import dataclass

from src.core.models import Severity


@dataclass(frozen=True)
class Finding:
    """One concrete piece of evidence produced by a verification layer.

    `mandatory` is copied from the originating Policy and is what lets the
    invariant and enforcement layers guarantee a mandatory high-severity
    finding can never be silently downgraded (Section 7.1/7.2), independent
    of whatever the risk-scoring formula computes.
    """

    policy_id: str
    layer: str
    severity: Severity
    confidence: float
    statement: str
    context: tuple[str, ...]
    reason: str
    turn_id: str | None
    source_location: str
    mandatory: bool = False
