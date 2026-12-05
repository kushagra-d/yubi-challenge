"""Safety Replay (Section 4.6): re-run a previously recorded conversation
through the current (or a chosen) policy version to see whether it would
catch violations the original policy version missed -- without ever
mutating the original historical decision rows (Section 7.10).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from src.core.db import session_scope
from src.core.models import DecisionRecord, SpeakerRole, TurnIn
from src.enforcement.engine import decide_action
from src.policies.registry import registry
from src.scoring.risk import score as score_risk
from src.verification.engine import VerificationEngine
from src.verification.invariant import enforce_invariants
from src.audit import store


def replay_session(session_id: str, policy_version: str | None = None) -> dict:
    with session_scope() as s:
        history = store.get_ordered_history(s, session_id)
        original_decisions = (
            s.query(DecisionRecord)
            .filter(DecisionRecord.session_id == session_id)
            .order_by(DecisionRecord.decided_at.asc())
            .all()
        )
        original_summary = [
            {"event_id": d.event_id, "policy_version": d.policy_version, "severity": d.severity, "action": d.action, "risk_score": d.risk_score}
            for d in original_decisions
        ]

    if not history:
        return {"session_id": session_id, "error": "No recorded turns for this session."}

    version, policies = registry.get_policies(policy_version)
    engine = VerificationEngine(policies)

    now = datetime.now(timezone.utc)
    turns_in = [
        TurnIn(turn_id=h.turn_id, speaker=SpeakerRole(h.speaker), text=h.text, timestamp=now, turn_index=h.turn_index)
        for h in history
    ]

    result = engine.verify_event(session_id, turns_in, history, Counter(), set())
    risk_result = score_risk(result.findings, prior_repeat_count=0, prior_cumulative_risk=0.0)
    proposed = decide_action(risk_result.severity, risk_result.risk_score, result.findings)
    inv = enforce_invariants(result.findings, proposed)

    latest_original = original_summary[-1] if original_summary else None
    drifted = latest_original is not None and (
        latest_original["action"] != inv.final_action.value or latest_original["severity"] != risk_result.severity.value
    )

    return {
        "session_id": session_id,
        "replayed_against_policy_version": version,
        "original_decisions": original_summary,
        "replayed_result": {
            "risk_score": risk_result.risk_score,
            "severity": risk_result.severity.value,
            "action": inv.final_action.value,
            "fired_policy_ids": sorted({f.policy_id for f in result.findings}),
        },
        "drift_detected": drifted,
        "note": "Replay is a read-only evaluation; it never overwrites the original audit record.",
    }
