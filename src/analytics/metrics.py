"""Observability & Analytics (Section 2G). Pure read-side aggregation over
the audit tables -- no state of its own.
"""
from __future__ import annotations

import math
from collections import Counter

from sqlalchemy import func

from src.core.db import session_scope
from src.core.models import (
    ConversationStateRecord,
    DecisionRecord,
    EventRecord,
    IncidentRecord,
    ViolationLogRecord,
)


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    k = (len(sorted_values) - 1) * pct
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    d0 = sorted_values[f] * (c - k)
    d1 = sorted_values[c] * (k - f)
    return d0 + d1


def summary() -> dict:
    with session_scope() as s:
        total_calls = s.query(func.count(EventRecord.id)).scalar() or 0
        total_conversations = s.query(func.count(ConversationStateRecord.session_id)).scalar() or 0
        total_violations = s.query(func.count(ViolationLogRecord.id)).scalar() or 0
        critical_incidents = (
            s.query(func.count(IncidentRecord.id))
            .filter(IncidentRecord.severity == "critical")
            .scalar() or 0
        )
        escalations = (
            s.query(func.count(DecisionRecord.id))
            .filter(DecisionRecord.action.in_(["escalate", "block"]))
            .scalar() or 0
        )
        total_decisions = s.query(func.count(DecisionRecord.id)).scalar() or 0
        passes = (
            s.query(func.count(DecisionRecord.id)).filter(DecisionRecord.action == "pass").scalar() or 0
        )

        policy_rows = (
            s.query(ViolationLogRecord.policy_id, func.count(ViolationLogRecord.id))
            .group_by(ViolationLogRecord.policy_id)
            .all()
        )
        policy_distribution = dict(sorted(policy_rows, key=lambda x: -x[1]))

        action_rows = (
            s.query(DecisionRecord.action, func.count(DecisionRecord.id))
            .group_by(DecisionRecord.action)
            .all()
        )
        action_distribution = dict(action_rows)

        severity_rows = (
            s.query(DecisionRecord.severity, func.count(DecisionRecord.id))
            .group_by(DecisionRecord.severity)
            .all()
        )
        severity_distribution = dict(severity_rows)

        latencies = sorted(
            v[0] for v in s.query(DecisionRecord.processing_ms).all() if v[0] is not None
        )

    pass_rate = (passes / total_decisions * 100.0) if total_decisions else 100.0

    return {
        "total_calls_processed": total_calls,
        "total_conversations_audited": total_conversations,
        "total_decisions": total_decisions,
        "violations_detected": total_violations,
        "critical_incidents": critical_incidents,
        "escalation_count": escalations,
        "safety_pass_rate_pct": round(pass_rate, 2),
        "policy_violation_distribution": policy_distribution,
        "action_distribution": action_distribution,
        "severity_distribution": severity_distribution,
        "latency_ms": {
            "avg": round(sum(latencies) / len(latencies), 4) if latencies else 0.0,
            "p50": round(_percentile(latencies, 0.50), 4),
            "p95": round(_percentile(latencies, 0.95), 4),
            "p99": round(_percentile(latencies, 0.99), 4),
            "max": round(max(latencies), 4) if latencies else 0.0,
            "sample_size": len(latencies),
        },
    }


def recent_decisions(limit: int = 100) -> list[dict]:
    with session_scope() as s:
        rows = (
            s.query(DecisionRecord, EventRecord)
            .join(EventRecord, EventRecord.event_id == DecisionRecord.event_id)
            .order_by(DecisionRecord.decided_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "event_id": d.event_id, "session_id": d.session_id,
                "agent_id": e.agent_id, "agent_type": e.agent_type,
                "client_account_id": e.client_account_id,
                "risk_score": d.risk_score, "severity": d.severity, "action": d.action,
                "policy_version": d.policy_version, "decided_at": d.decided_at,
                "processing_ms": d.processing_ms,
            }
            for d, e in rows
        ]


def ingestion_stats() -> dict:
    with session_scope() as s:
        total_events = s.query(func.count(EventRecord.id)).scalar() or 0
        processed_events = s.query(func.count(EventRecord.id)).filter(EventRecord.processed.is_(True)).scalar() or 0
        from src.core.models import TurnRecord
        total_turns = s.query(func.count(TurnRecord.id)).scalar() or 0
    return {
        "total_events": total_events,
        "processed_events": processed_events,
        "unprocessed_events": total_events - processed_events,
        "total_turns": total_turns,
    }


def throughput_timeseries(bucket_seconds: int = 1) -> list[dict]:
    """Decisions-per-bucket, bucketed by wall-clock decided_at. Used for the
    System Health throughput chart -- buckets of 1 real second are
    meaningful for a benchmark run, not for sparse interactive demo data."""
    with session_scope() as s:
        rows = s.query(DecisionRecord.decided_at).order_by(DecisionRecord.decided_at.asc()).all()
    if not rows:
        return []
    buckets: dict[int, int] = {}
    t0 = rows[0][0].timestamp()
    for (ts,) in rows:
        bucket = int((ts.timestamp() - t0) // bucket_seconds)
        buckets[bucket] = buckets.get(bucket, 0) + 1
    return [{"bucket_start_s": b * bucket_seconds, "count": c} for b, c in sorted(buckets.items())]


def recent_incidents(limit: int = 50, severity: str | None = None) -> list[dict]:
    with session_scope() as s:
        q = s.query(IncidentRecord).order_by(IncidentRecord.created_at.desc())
        if severity:
            q = q.filter(IncidentRecord.severity == severity)
        rows = q.limit(limit).all()
        return [
            {
                "id": r.id, "session_id": r.session_id, "event_id": r.event_id,
                "agent_id": r.agent_id, "client_account_id": r.client_account_id,
                "policy_version": r.policy_version, "severity": r.severity,
                "action": r.action, "risk_score": r.risk_score,
                "policy_ids": r.policy_ids, "evidence": r.evidence_json,
                "created_at": r.created_at,
            }
            for r in rows
        ]


def conversation_timeline(session_id: str) -> dict:
    from src.audit.store import get_ordered_history
    with session_scope() as s:
        history = get_ordered_history(s, session_id)
        violations = (
            s.query(ViolationLogRecord)
            .filter(ViolationLogRecord.session_id == session_id)
            .order_by(ViolationLogRecord.created_at.asc())
            .all()
        )
        decisions = (
            s.query(DecisionRecord)
            .filter(DecisionRecord.session_id == session_id)
            .order_by(DecisionRecord.decided_at.asc())
            .all()
        )
        return {
            "turns": [{"turn_id": h.turn_id, "speaker": h.speaker, "text": h.text, "turn_index": h.turn_index} for h in history],
            "violations": [
                {
                    "policy_id": v.policy_id, "layer": v.layer, "severity": v.severity,
                    "confidence": v.confidence, "statement": v.statement, "reason": v.reason,
                    "turn_id": v.turn_id, "source_location": v.source_location,
                }
                for v in violations
            ],
            "decisions": [
                {
                    "event_id": d.event_id, "risk_score": d.risk_score, "severity": d.severity,
                    "action": d.action, "policy_version": d.policy_version, "decided_at": d.decided_at,
                }
                for d in decisions
            ],
        }
