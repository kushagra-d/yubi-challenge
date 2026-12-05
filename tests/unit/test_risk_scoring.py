import pytest
from hypothesis import given, strategies as st

from src.core.models import Severity
from src.scoring.risk import CUMULATIVE_CARRYOVER_WEIGHT, score
from src.verification.types import Finding


def _finding(policy_id="P1", severity=Severity.MEDIUM, confidence=1.0, mandatory=False):
    return Finding(
        policy_id=policy_id, layer="rule_based", severity=severity, confidence=confidence,
        statement="stmt", context=(), reason="because", turn_id="t1",
        source_location="session=s:turn=0", mandatory=mandatory,
    )


def test_no_findings_is_zero_risk():
    result = score([])
    assert result.risk_score == 0.0
    assert result.severity == Severity.NONE


def test_single_critical_finding_scores_high():
    result = score([_finding(severity=Severity.CRITICAL, confidence=1.0)])
    assert result.risk_score >= 80.0
    assert result.severity == Severity.CRITICAL


def test_diminishing_returns_for_multiple_low_findings():
    one = score([_finding(severity=Severity.LOW)])
    five = score([_finding(policy_id=f"P{i}", severity=Severity.LOW) for i in range(5)])
    single_critical = score([_finding(severity=Severity.CRITICAL)])
    assert five.risk_score > one.risk_score
    # Five LOW findings should not out-rank one CRITICAL finding (Section 2C design intent).
    assert five.risk_score < single_critical.risk_score


def test_mandatory_finding_sets_severity_floor_even_with_low_score():
    result = score([_finding(severity=Severity.HIGH, confidence=0.01, mandatory=True)])
    assert result.severity in (Severity.HIGH, Severity.CRITICAL)


def test_repeat_multiplier_increases_score():
    base = score([_finding(severity=Severity.MEDIUM)], prior_repeat_count=0)
    repeated = score([_finding(severity=Severity.MEDIUM)], prior_repeat_count=5)
    assert repeated.risk_score > base.risk_score


def test_cumulative_blend_carries_prior_session_risk():
    low_prior = score([_finding(severity=Severity.LOW)], prior_cumulative_risk=0.0)
    high_prior = score([_finding(severity=Severity.LOW)], prior_cumulative_risk=100.0)
    assert high_prior.risk_score > low_prior.risk_score


def test_finding_free_event_decays_prior_risk_instead_of_resetting_to_zero():
    """Regression test for a bug found in post-submission audit: a
    finding-free event previously hit an early return that ignored
    `prior_cumulative_risk` entirely, hard-resetting a session's
    accumulated risk to 0.0 the instant a single benign turn followed a
    severe violation -- contradicting the documented "persists and decays
    smoothly" design. Fixed so the carry-forward term still applies even
    with zero findings this event."""
    result = score([], prior_cumulative_risk=92.0)
    assert result.risk_score == pytest.approx(CUMULATIVE_CARRYOVER_WEIGHT * 92.0)
    assert result.risk_score > 0.0

    # And it keeps decaying geometrically over consecutive benign events,
    # rather than snapping to zero after the first one.
    second = score([], prior_cumulative_risk=result.risk_score)
    assert 0.0 < second.risk_score < result.risk_score


@given(
    severities=st.lists(st.sampled_from(list(Severity)), min_size=0, max_size=8),
    confidences=st.lists(st.floats(min_value=0.0, max_value=1.0, allow_nan=False), min_size=0, max_size=8),
    prior_repeat=st.integers(min_value=0, max_value=20),
    prior_cum=st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
)
def test_risk_score_always_within_bounds(severities, confidences, prior_repeat, prior_cum):
    n = min(len(severities), len(confidences))
    findings = [
        _finding(policy_id=f"P{i}", severity=severities[i], confidence=confidences[i])
        for i in range(n)
    ]
    result = score(findings, prior_repeat_count=prior_repeat, prior_cumulative_risk=prior_cum)
    assert 0.0 <= result.risk_score <= 100.0
