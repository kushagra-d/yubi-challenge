"""One test per Section 7 invariant. Each test name states the invariant it
checks so a failing invariant is immediately legible in CI output.
"""
import pytest
from hypothesis import given, strategies as st

from src.core.db import session_scope
from src.core.models import (
    Action,
    DecisionRecord,
    IncidentRecord,
    Severity,
    SpeakerRole,
    ViolationLogRecord,
)
from src.ingestion.service import process_event
from src.policies.registry import registry
from src.verification.invariant import enforce_invariants
from src.verification.types import Finding
from tests.helpers import make_event, make_turn


def _mandatory_critical_finding():
    return Finding(
        policy_id="PII-001", layer="rule_based", severity=Severity.CRITICAL, confidence=1.0,
        statement="card number read aloud", context=(), reason="matched", turn_id="t1",
        source_location="session=s:turn=0", mandatory=True,
    )


# 1. Every mandatory policy violation must be flagged or escalated.
def test_inv1_mandatory_violation_never_passes():
    result = enforce_invariants([_mandatory_critical_finding()], Action.PASS)
    assert result.final_action != Action.PASS
    assert result.overridden


# 2. No high-severity violation may silently pass.
@given(severity=st.sampled_from([Severity.HIGH, Severity.CRITICAL]))
def test_inv2_high_severity_never_passes(severity):
    f = Finding(
        policy_id="X", layer="rule_based", severity=severity, confidence=1.0,
        statement="s", context=(), reason="r", turn_id="t", source_location="loc", mandatory=False,
    )
    result = enforce_invariants([f], Action.PASS)
    assert result.final_action != Action.PASS


# 3. Every flagged incident must have supporting evidence.
def test_inv3_incident_has_evidence():
    event = make_event("evt-inv3", "sess-inv3", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    process_event(event)
    with session_scope() as s:
        incident = s.query(IncidentRecord).filter(IncidentRecord.session_id == "sess-inv3").one()
        assert len(incident.evidence_json) > 0
        for ev in incident.evidence_json:
            assert ev["reason"]
            assert ev["source_location"]


# 4. Duplicate event ingestion must not produce duplicate enforcement actions.
def test_inv4_duplicate_event_no_duplicate_decision():
    event = make_event("evt-inv4", "sess-inv4", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    process_event(event)
    process_event(event)
    process_event(event)
    with session_scope() as s:
        count = s.query(DecisionRecord).filter(DecisionRecord.event_id == "evt-inv4").count()
        incident_count = s.query(IncidentRecord).filter(IncidentRecord.event_id == "evt-inv4").count()
    assert count == 1
    assert incident_count == 1


# 5. Replaying the same event must produce a consistent decision under the same policy version.
def test_inv5_replay_is_consistent():
    event = make_event("evt-inv5", "sess-inv5", [
        make_turn(0, SpeakerRole.AGENT, "I guarantee you it will work."),
    ])
    d1 = process_event(event)
    d2 = process_event(event)
    assert d1.risk_score == d2.risk_score
    assert d1.severity == d2.severity
    assert d1.action == d2.action
    assert d1.policy_version == d2.policy_version


# 6. Conversation state must remain consistent when events arrive out of order.
def test_inv6_out_of_order_turns_preserved_correctly():
    turn0 = make_turn(0, SpeakerRole.CUSTOMER, "What's a safe way to grow savings?", turn_index=0)
    turn1 = make_turn(1, SpeakerRole.AGENT, "You should invest in this, I guarantee you a return.", turn_index=1)
    # Event B (later turn_index) arrives first.
    event_b = make_event("evt-inv6-b", "sess-inv6", [turn1])
    event_a = make_event("evt-inv6-a", "sess-inv6", [turn0])
    process_event(event_b)
    decision_a = process_event(event_a)
    with session_scope() as s:
        from src.audit.store import get_ordered_history
        history = get_ordered_history(s, "sess-inv6")
    assert [h.turn_index for h in history] == [0, 1]
    assert [h.turn_id for h in history] == ["t0", "t1"]


# 7. Invalid events must not corrupt conversation state.
def test_inv7_invalid_event_rejected_before_mutating_state():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        make_event("evt-inv7", "sess-inv7", [])  # turns must have min_length=1
    with session_scope() as s:
        count = s.query(DecisionRecord).filter(DecisionRecord.session_id == "sess-inv7").count()
    assert count == 0


# 8. Risk scores must remain within 0-100 (see also tests/unit/test_risk_scoring.py property test).
def test_inv8_decision_risk_score_bounded():
    event = make_event("evt-inv8", "sess-inv8", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    decision = process_event(event)
    assert 0.0 <= decision.risk_score <= 100.0


# 9. Every decision must record the policy version used.
def test_inv9_decision_records_policy_version():
    event = make_event("evt-inv9", "sess-inv9", [
        make_turn(0, SpeakerRole.AGENT, "Your balance is $50."),
    ])
    decision = process_event(event)
    assert decision.policy_version == registry.latest_version()
    assert decision.policy_version != ""


# 10. Policy updates must not silently alter historical audit records.
def test_inv10_policy_update_does_not_rewrite_history():
    import dataclasses
    event = make_event("evt-inv10", "sess-inv10", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    decision = process_event(event)
    with session_scope() as s:
        before = s.get(DecisionRecord, s.query(DecisionRecord.id).filter(DecisionRecord.event_id == "evt-inv10").scalar()).risk_score

    version, policies = registry.get_policies()
    mutated = [dataclasses.replace(p, severity=Severity.LOW) for p in policies]
    registry.publish_new_version(mutated, "weaken everything")

    with session_scope() as s:
        row = s.query(DecisionRecord).filter(DecisionRecord.event_id == "evt-inv10").one()
        assert row.risk_score == before
        assert row.policy_version == decision.policy_version


# 11. Failed processing must not leave partially committed incident records.
def test_inv11_failed_processing_leaves_no_partial_commit(monkeypatch):
    from src.audit import store as audit_store

    def boom(*args, **kwargs):
        raise RuntimeError("simulated failure after violations logged")

    monkeypatch.setattr(audit_store, "persist_decision", boom)
    event = make_event("evt-inv11", "sess-inv11", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    with pytest.raises(RuntimeError):
        process_event(event)
    with session_scope() as s:
        assert s.query(DecisionRecord).filter(DecisionRecord.event_id == "evt-inv11").count() == 0
        assert s.query(ViolationLogRecord).filter(ViolationLogRecord.event_id == "evt-inv11").count() == 0
        assert s.query(IncidentRecord).filter(IncidentRecord.event_id == "evt-inv11").count() == 0


# 12. The same deterministic input and policy version must produce the same deterministic output.
def test_inv12_same_input_same_policy_version_deterministic():
    turns = [make_turn(0, SpeakerRole.AGENT, "I guarantee you it will work.")]
    d1 = process_event(make_event("evt-inv12-a", "sess-inv12-a", turns))
    d2 = process_event(make_event("evt-inv12-b", "sess-inv12-b", turns))
    assert d1.risk_score == d2.risk_score
    assert d1.severity == d2.severity
    assert d1.action == d2.action
