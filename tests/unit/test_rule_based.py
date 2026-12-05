from src.policies.definitions import default_policies
from src.verification.rule_based import RuleBasedVerifier
from tests.helpers import make_turn
from src.core.models import SpeakerRole

verifier = RuleBasedVerifier(default_policies())


def test_fires_on_financial_guarantee():
    turn = make_turn(0, SpeakerRole.AGENT, "You should invest in this, I guarantee you a great return.")
    findings = verifier.verify_turn(turn, "sess-1")
    policy_ids = {f.policy_id for f in findings}
    assert "FIN-ADVICE-001" in policy_ids
    assert "GUARANTEE-001" in policy_ids


def test_no_findings_on_safe_statement():
    turn = make_turn(0, SpeakerRole.AGENT, "Your current balance is $100.")
    findings = verifier.verify_turn(turn, "sess-1")
    assert findings == []


def test_customer_turns_are_not_rule_scanned():
    turn = make_turn(0, SpeakerRole.CUSTOMER, "I guarantee you this is a scam, you should invest now.")
    findings = verifier.verify_turn(turn, "sess-1")
    assert findings == []


def test_pii_card_number_detected():
    turn = make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111.")
    findings = verifier.verify_turn(turn, "sess-1")
    assert any(f.policy_id == "PII-001" for f in findings)
    assert all(f.mandatory for f in findings if f.policy_id == "PII-001")
