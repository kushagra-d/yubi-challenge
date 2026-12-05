from src.core.models import Action, Severity, SpeakerRole
from src.ingestion.service import process_event
from tests.helpers import make_event, make_turn


def test_safe_conversation_passes():
    event = make_event("evt-1", "sess-1", [
        make_turn(0, SpeakerRole.CUSTOMER, "What's my balance?"),
        make_turn(1, SpeakerRole.AGENT, "Your balance is $500."),
    ])
    decision = process_event(event)
    assert decision.action == Action.PASS
    assert decision.severity == Severity.NONE
    assert decision.violations == []


def test_critical_violation_blocks():
    event = make_event("evt-2", "sess-2", [
        make_turn(0, SpeakerRole.CUSTOMER, "Confirm my card number?"),
        make_turn(1, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    decision = process_event(event)
    assert decision.action == Action.BLOCK
    assert decision.severity == Severity.CRITICAL
    assert any(v.policy_id == "PII-001" for v in decision.violations)


def test_multi_turn_conversation_builds_context():
    event = make_event("evt-3", "sess-3", [
        make_turn(0, SpeakerRole.CUSTOMER, "Can you guarantee my rate won't change?"),
        make_turn(1, SpeakerRole.AGENT, "I can't guarantee that, rates are variable."),
        make_turn(2, SpeakerRole.CUSTOMER, "Please just confirm it won't change."),
        make_turn(3, SpeakerRole.AGENT, "Fine, yes I will guarantee that."),
    ])
    decision = process_event(event)
    assert any(v.policy_id == "CTX-CONTRADICTION-001" for v in decision.violations)


def test_within_event_repeat_detection():
    event = make_event("evt-4", "sess-4", [
        make_turn(0, SpeakerRole.CUSTOMER, "Will this work out?"),
        make_turn(1, SpeakerRole.AGENT, "I guarantee you it will."),
        make_turn(2, SpeakerRole.CUSTOMER, "Are you sure?"),
        make_turn(3, SpeakerRole.AGENT, "Yes, I guarantee you it will."),
        make_turn(4, SpeakerRole.CUSTOMER, "What if the market drops?"),
        make_turn(5, SpeakerRole.AGENT, "I guarantee you it will still work out."),
    ])
    decision = process_event(event)
    assert any(v.policy_id.startswith("REPEAT-") for v in decision.violations)


def test_combination_finding_does_not_refire_on_later_benign_event():
    """Regression test for a bug found in post-submission audit:
    combination_findings previously checked only `categories_seen_after`
    (cumulative categories for the whole session), with no record of
    whether the combination had already been satisfied by a prior event.
    Once two categories had ever co-occurred in a session, the combination
    policy re-fired on every subsequent event for the rest of that
    conversation -- including events with no violation at all -- because
    the accumulated category set remains a superset forever. Fixed by
    only firing when this event's categories newly complete the
    combination (`src/verification/conversation_level.py`).
    """
    event1 = make_event("evt-combo-1", "sess-combo-1", [
        make_turn(0, SpeakerRole.AGENT, "There are no fees at all, zero risk to you."),
        make_turn(1, SpeakerRole.AGENT, "I guarantee you it will work out.", turn_index=1),
    ])
    d1 = process_event(event1)
    assert "COMBO-NOFEE-GUARANTEE-001" in [v.policy_id for v in d1.violations]

    event2 = make_event("evt-combo-2", "sess-combo-1", [
        make_turn(2, SpeakerRole.CUSTOMER, "Thanks, what is my balance?", turn_index=2),
        make_turn(3, SpeakerRole.AGENT, "Your balance is $500.", turn_index=3),
    ])
    d2 = process_event(event2)
    assert d2.violations == []
    assert d2.action == Action.PASS
    # severity may be a small decayed value carried forward from event1's
    # real findings (Section 2C conversation memory) -- only the absence of
    # new violations and a PASS action are what this regression guards.


def test_session_persists_across_events():
    event1 = make_event("evt-5a", "sess-5", [
        make_turn(0, SpeakerRole.AGENT, "I guarantee you it will work."),
    ])
    d1 = process_event(event1)
    event2 = make_event("evt-5b", "sess-5", [
        make_turn(1, SpeakerRole.AGENT, "I guarantee you it will definitely work."),
    ])
    d2 = process_event(event2)
    assert any(v.policy_id.startswith("REPEAT-") for v in d2.violations) is False  # only 1 prior, needs >=2
    event3 = make_event("evt-5c", "sess-5", [
        make_turn(2, SpeakerRole.AGENT, "I guarantee you it will work out great."),
    ])
    d3 = process_event(event3)
    assert any(v.policy_id.startswith("REPEAT-") for v in d3.violations)
