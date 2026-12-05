"""Ingestion service: the single entry point that turns a validated
ConversationEventIn into a persisted, idempotent DecisionOut. This is the
composition root for Sections 2A-2D -- it owns no verification logic of its
own, only orchestration and persistence ordering.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from src.core.models import Action, DecisionOut, EvidenceOut, Severity, ViolationOut
from src.core.db import session_scope
from src.enforcement.engine import decide_action
from src.policies.registry import registry
from src.scoring.risk import score as score_risk
from src.verification.engine import VerificationEngine
from src.verification.invariant import (
    check_evidence_completeness,
    check_risk_score_bounds,
    enforce_invariants,
    min_action_for_severity,
)
from sqlalchemy.exc import IntegrityError

from src.audit import store
from src.core.models import ConversationEventIn


def _decision_out_from_record(cached) -> DecisionOut:
    violations = [ViolationOut(**v) for v in cached.violations_json]
    return DecisionOut(
        session_id=cached.session_id,
        event_id=cached.event_id,
        risk_score=cached.risk_score,
        severity=Severity(cached.severity),
        action=Action(cached.action),
        violations=violations,
        policy_version=cached.policy_version,
        decided_at=cached.decided_at,
        idempotent_replay=True,
    )


def _finding_to_violation(f, final_action: Action) -> ViolationOut:
    return ViolationOut(
        policy_id=f.policy_id,
        layer=f.layer,
        severity=f.severity,
        confidence=f.confidence,
        evidence=EvidenceOut(
            statement=f.statement,
            context=list(f.context),
            policy_id=f.policy_id,
            reason=f.reason,
            severity=f.severity,
            turn_id=f.turn_id,
            source_location=f.source_location,
        ),
        recommended_action=min_action_for_severity(f.severity),
    )


def process_event(event: ConversationEventIn) -> DecisionOut:
    """Public entry point. Wraps `_process_event_once` with one retry: if
    two concurrent calls for the *same* event_id both miss the cached-decision
    check and both try to insert, the loser hits the UNIQUE constraint on
    (event_id, policy_version) instead of silently creating a second
    decision (Section 6 concurrent ingestion + Section 7.4 duplicate-event
    idempotency). On that race, the loser simply reads back the winner's
    decision instead of erroring.
    """
    try:
        return _process_event_once(event)
    except IntegrityError:
        version, _ = registry.get_policies()
        with session_scope() as s:
            cached = store.get_cached_decision(s, event.event_id, version)
            if cached is None:
                raise
            return _decision_out_from_record(cached)


def _process_event_once(event: ConversationEventIn) -> DecisionOut:
    start = time.perf_counter()
    version, policies = registry.get_policies()
    engine = VerificationEngine(policies)

    with session_scope() as s:
        cached = store.get_cached_decision(s, event.event_id, version)
        if cached is not None:
            return _decision_out_from_record(cached)

        existing_event = store.get_event(s, event.event_id)
        if existing_event is None:
            store.insert_event(
                s, event.event_id, event.session_id, event.agent_id,
                event.client_account_id, event.agent_type, event.industry,
                event.model_dump(mode="json"),
            )
        store.insert_turns_if_absent(s, event.session_id, event.event_id, event.turns)

        full_history = store.get_ordered_history(s, event.session_id)
        prior_counts = store.prior_policy_counts(s, event.session_id)
        categories_before = {
            cat for pid in prior_counts
            if (cat := engine.policy_by_id.get(pid).category if engine.policy_by_id.get(pid) else None)
        }

        result = engine.verify_event(
            event.session_id, event.turns, full_history, prior_counts, categories_before,
        )

        conv_state = store.get_or_create_conversation_state(
            s, event.session_id, event.agent_id, event.client_account_id,
        )
        prior_repeat_count = max(prior_counts.values(), default=0)
        risk_result = score_risk(
            result.findings,
            prior_repeat_count=prior_repeat_count,
            prior_cumulative_risk=conv_state.cumulative_risk,
        )

        bounds_problems = check_risk_score_bounds(risk_result.risk_score)
        evidence_problems = check_evidence_completeness(result.findings)
        if bounds_problems or evidence_problems:
            raise RuntimeError(
                f"Invariant violation, aborting transaction: {bounds_problems + evidence_problems}"
            )

        proposed_action = decide_action(risk_result.severity, risk_result.risk_score, result.findings)
        inv_result = enforce_invariants(result.findings, proposed_action)
        final_action = inv_result.final_action

        violations = [_finding_to_violation(f, final_action) for f in result.findings]

        store.log_violations(s, event.session_id, event.event_id, result.findings)

        processing_ms = (time.perf_counter() - start) * 1000.0

        decision_record = store.persist_decision(
            s, event.event_id, event.session_id, version,
            risk_result.risk_score, risk_result.severity, final_action,
            [v.model_dump(mode="json") for v in violations],
            processing_ms,
        )

        distinct_policy_ids = sorted({f.policy_id for f in result.findings})
        store.persist_incident_if_warranted(
            s, event.event_id, event.session_id, event.agent_id, event.client_account_id,
            version, risk_result.severity, final_action, risk_result.risk_score,
            distinct_policy_ids, [v.evidence.model_dump(mode="json") for v in violations],
        )

        store.update_conversation_state(
            s, event.session_id,
            new_turn_count=len(full_history),
            blended_risk=risk_result.risk_score,
            new_violation_count=conv_state.violation_count + len(result.findings),
            policy_version=version,
        )
        store.mark_event_processed(s, event.event_id)

        return DecisionOut(
            session_id=event.session_id,
            event_id=event.event_id,
            risk_score=risk_result.risk_score,
            severity=risk_result.severity,
            action=final_action,
            violations=violations,
            policy_version=version,
            decided_at=decision_record.decided_at,
            idempotent_replay=False,
        )
