"""Audit and Persistence Layer (Section 3.8). All writes for a single event
happen inside one transaction (src/core/db.py session_scope) so a failure
partway through never leaves a partial decision/incident pair behind
(Section 7.11).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.core.config import INCIDENT_SEVERITY_FLOOR
from src.core.models import (
    SEVERITY_ORDER,
    Action,
    ConversationStateRecord,
    DecisionRecord,
    EventRecord,
    IncidentRecord,
    Severity,
    TurnRecord,
    ViolationLogRecord,
)
from src.verification.contextual import HistoryTurn
from src.verification.types import Finding


def get_cached_decision(s: Session, event_id: str, policy_version: str) -> DecisionRecord | None:
    return (
        s.query(DecisionRecord)
        .filter(DecisionRecord.event_id == event_id, DecisionRecord.policy_version == policy_version)
        .one_or_none()
    )


def get_event(s: Session, event_id: str) -> EventRecord | None:
    return s.query(EventRecord).filter(EventRecord.event_id == event_id).one_or_none()


def insert_event(s: Session, event_id, session_id, agent_id, client_account_id, agent_type, industry, raw_payload) -> EventRecord:
    rec = EventRecord(
        event_id=event_id, session_id=session_id, agent_id=agent_id,
        client_account_id=client_account_id, agent_type=agent_type,
        industry=industry, raw_payload=raw_payload,
    )
    s.add(rec)
    s.flush()
    return rec


def insert_turns_if_absent(s: Session, session_id: str, event_id: str, turns: list) -> list[str]:
    """Insert each turn keyed by (session_id, turn_id); duplicates are
    silently skipped (Section 1A duplicate-event handling applied at turn
    granularity too). Returns the turn_ids actually inserted."""
    existing = {
        t.turn_id for t in s.query(TurnRecord.turn_id).filter(TurnRecord.session_id == session_id).all()
    }
    inserted = []
    for t in turns:
        if t.turn_id in existing:
            continue
        s.add(TurnRecord(
            session_id=session_id, turn_id=t.turn_id, event_id=event_id,
            speaker=t.speaker.value, text=t.text, turn_index=t.turn_index,
            timestamp=t.timestamp,
        ))
        existing.add(t.turn_id)
        inserted.append(t.turn_id)
    s.flush()
    return inserted


def get_ordered_history(s: Session, session_id: str) -> list[HistoryTurn]:
    """Full session history ordered by turn_index (not arrival order) --
    this is what makes out-of-order turn arrival safe (Section 7.6)."""
    rows = (
        s.query(TurnRecord)
        .filter(TurnRecord.session_id == session_id)
        .order_by(TurnRecord.turn_index.asc())
        .all()
    )
    return [HistoryTurn(r.turn_id, r.speaker, r.text, r.turn_index) for r in rows]


def get_or_create_conversation_state(s: Session, session_id: str, agent_id: str, client_account_id: str) -> ConversationStateRecord:
    state = s.get(ConversationStateRecord, session_id)
    if state is None:
        state = ConversationStateRecord(
            session_id=session_id, agent_id=agent_id, client_account_id=client_account_id,
        )
        s.add(state)
        s.flush()
    return state


def prior_policy_counts(s: Session, session_id: str) -> Counter:
    rows = (
        s.query(ViolationLogRecord.policy_id, func.count(ViolationLogRecord.id))
        .filter(ViolationLogRecord.session_id == session_id)
        .group_by(ViolationLogRecord.policy_id)
        .all()
    )
    return Counter({pid: count for pid, count in rows})


def log_violations(s: Session, session_id: str, event_id: str, findings: list[Finding]) -> None:
    for f in findings:
        s.add(ViolationLogRecord(
            session_id=session_id, event_id=event_id, turn_id=f.turn_id,
            policy_id=f.policy_id, layer=f.layer, severity=f.severity.value,
            confidence=f.confidence, statement=f.statement, context_json=list(f.context),
            reason=f.reason, source_location=f.source_location, mandatory=f.mandatory,
        ))
    s.flush()


def persist_decision(
    s: Session, event_id: str, session_id: str, policy_version: str,
    risk_score: float, severity: Severity, action: Action,
    violations_payload: list[dict], processing_ms: float,
) -> DecisionRecord:
    rec = DecisionRecord(
        event_id=event_id, session_id=session_id, policy_version=policy_version,
        risk_score=risk_score, severity=severity.value, action=action.value,
        violations_json=violations_payload, processing_ms=processing_ms,
    )
    s.add(rec)
    s.flush()
    return rec


def persist_incident_if_warranted(
    s: Session, event_id: str, session_id: str, agent_id: str, client_account_id: str,
    policy_version: str, severity: Severity, action: Action, risk_score: float,
    policy_ids: list[str], evidence_payload: list[dict],
) -> IncidentRecord | None:
    if SEVERITY_ORDER[severity] < SEVERITY_ORDER[Severity(INCIDENT_SEVERITY_FLOOR)]:
        return None
    if action == Action.PASS:
        return None
    rec = IncidentRecord(
        session_id=session_id, event_id=event_id, agent_id=agent_id,
        client_account_id=client_account_id, policy_version=policy_version,
        severity=severity.value, action=action.value, risk_score=risk_score,
        policy_ids=policy_ids, evidence_json=evidence_payload,
    )
    s.add(rec)
    s.flush()
    return rec


def update_conversation_state(
    s: Session, session_id: str, new_turn_count: int, blended_risk: float,
    new_violation_count: int, policy_version: str,
) -> None:
    state = s.get(ConversationStateRecord, session_id)
    state.turn_count = new_turn_count
    state.cumulative_risk = blended_risk
    state.violation_count = new_violation_count
    state.last_decision_at = datetime.now(timezone.utc)
    state.last_policy_version = policy_version


def mark_event_processed(s: Session, event_id: str) -> None:
    rec = get_event(s, event_id)
    if rec is not None:
        rec.processed = True
