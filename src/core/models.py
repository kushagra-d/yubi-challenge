"""Core domain models shared across the ingestion, verification, and audit layers.

Pydantic models validate data crossing the API boundary (Section 1A: schema
validation). SQLAlchemy models persist the audit trail (Section 8: audit and
persistence layer). The two are kept distinct on purpose -- the wire format
and the storage format are allowed to diverge without coupling callers to
schema internals.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class SpeakerRole(str, enum.Enum):
    AGENT = "agent"
    CUSTOMER = "customer"
    SYSTEM = "system"


class Severity(str, enum.Enum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Action(str, enum.Enum):
    PASS = "pass"
    FLAG = "flag"
    ESCALATE = "escalate"
    BLOCK = "block"


# Total ordering used to pick the most severe outcome when combining results
# from independent verification layers (rule/contextual/conversation/invariant).
SEVERITY_ORDER: dict[Severity, int] = {
    Severity.NONE: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}

ACTION_ORDER: dict[Action, int] = {
    Action.PASS: 0,
    Action.FLAG: 1,
    Action.ESCALATE: 2,
    Action.BLOCK: 3,
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------
# Wire schemas (Pydantic) -- Section 1A ingestion contract
# --------------------------------------------------------------------------

class TurnIn(BaseModel):
    """A single utterance within a conversation event."""

    turn_id: str = Field(..., min_length=1, max_length=128)
    speaker: SpeakerRole
    text: str = Field(..., min_length=0, max_length=8000)
    timestamp: datetime
    turn_index: int = Field(..., ge=0)

    @field_validator("timestamp")
    @classmethod
    def _tz_aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v


class ConversationEventIn(BaseModel):
    """A batch of turns for one conversation, as received from a client.

    One event may carry one or many turns (append to an existing session).
    `event_id` is the idempotency key -- Section 1A duplicate-event handling.
    """

    event_id: str = Field(..., min_length=1, max_length=128)
    session_id: str = Field(..., min_length=1, max_length=128)
    agent_id: str = Field(..., min_length=1, max_length=128)
    client_account_id: str = Field(..., min_length=1, max_length=128)
    agent_type: str = Field(default="generic")
    industry: str = Field(default="financial_services")
    turns: list[TurnIn] = Field(..., min_length=1)
    metadata: dict = Field(default_factory=dict)

    @field_validator("turns")
    @classmethod
    def _turns_not_empty(cls, v: list[TurnIn]) -> list[TurnIn]:
        if not v:
            raise ValueError("turns must contain at least one entry")
        return v


class EvidenceOut(BaseModel):
    statement: str
    context: list[str] = Field(default_factory=list)
    policy_id: str
    reason: str
    severity: Severity
    turn_id: str | None = None
    source_location: str


class ViolationOut(BaseModel):
    policy_id: str
    layer: str
    severity: Severity
    confidence: float = Field(..., ge=0.0, le=1.0)
    evidence: EvidenceOut
    recommended_action: Action


class DecisionOut(BaseModel):
    session_id: str
    event_id: str
    risk_score: float = Field(..., ge=0.0, le=100.0)
    severity: Severity
    action: Action
    violations: list[ViolationOut]
    policy_version: str
    decided_at: datetime
    idempotent_replay: bool = False


# --------------------------------------------------------------------------
# Persistence schemas (SQLAlchemy) -- Section 8 audit and persistence layer
# --------------------------------------------------------------------------

class Base(DeclarativeBase):
    pass


class EventRecord(Base):
    """Raw ingested event, kept verbatim for traceability (Section 1A)."""

    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("event_id", name="uq_event_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    agent_id: Mapped[str] = mapped_column(String(128), index=True)
    client_account_id: Mapped[str] = mapped_column(String(128), index=True)
    agent_type: Mapped[str] = mapped_column(String(64), default="generic")
    industry: Mapped[str] = mapped_column(String(64), default="financial_services")
    raw_payload: Mapped[dict] = mapped_column(JSON)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed: Mapped[bool] = mapped_column(default=False)


class TurnRecord(Base):
    """Normalized turn, ordered by `turn_index` not arrival order (Section 1A:
    out-of-order events must not corrupt conversation state)."""

    __tablename__ = "turns"
    __table_args__ = (
        UniqueConstraint("session_id", "turn_id", name="uq_session_turn"),
        Index("ix_turns_session_order", "session_id", "turn_index"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    turn_id: Mapped[str] = mapped_column(String(128))
    event_id: Mapped[str] = mapped_column(String(128))
    speaker: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(String(8000))
    turn_index: Mapped[int] = mapped_column(Integer)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    inserted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConversationStateRecord(Base):
    """One row per session: the materialized, append-only-derived state used
    by conversation-level and contextual verification layers."""

    __tablename__ = "conversation_state"

    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(128))
    client_account_id: Mapped[str] = mapped_column(String(128))
    turn_count: Mapped[int] = mapped_column(Integer, default=0)
    cumulative_risk: Mapped[float] = mapped_column(Float, default=0.0)
    violation_count: Mapped[int] = mapped_column(Integer, default=0)
    last_decision_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_policy_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ViolationLogRecord(Base):
    """One row per Finding produced by any verification layer, kept even
    for findings that don't end up driving the final action. This is the
    raw material behind repeated-violation detection, conversation-level
    category tracking, and the incident timeline's evidence view."""

    __tablename__ = "violation_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    turn_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    policy_id: Mapped[str] = mapped_column(String(64), index=True)
    layer: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    statement: Mapped[str] = mapped_column(String(8000))
    context_json: Mapped[list] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(2000))
    source_location: Mapped[str] = mapped_column(String(256))
    mandatory: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DecisionRecord(Base):
    """One row per (event_id, policy_version): the enforcement decision.

    Idempotency invariant (Section 7.4/7.5): re-processing the same event_id
    under the same policy_version must not create a second row and must
    return the same decision -- enforced by the unique constraint plus an
    upsert-on-conflict read in the ingestion service, not by a pre-check
    query (avoids a race between check and insert).
    """

    __tablename__ = "decisions"
    __table_args__ = (
        UniqueConstraint("event_id", "policy_version", name="uq_decision_event_policy"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    policy_version: Mapped[str] = mapped_column(String(32), index=True)
    risk_score: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(16))
    violations_json: Mapped[list] = mapped_column(JSON)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processing_ms: Mapped[float] = mapped_column(Float, default=0.0)


class IncidentRecord(Base):
    """A durable, evidence-backed incident. Created for FLAG/ESCALATE/BLOCK
    decisions above the configured incident threshold (Section 4.2/4.7)."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    event_id: Mapped[str] = mapped_column(String(128), index=True)
    agent_id: Mapped[str] = mapped_column(String(128), index=True)
    client_account_id: Mapped[str] = mapped_column(String(128), index=True)
    policy_version: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16), index=True)
    action: Mapped[str] = mapped_column(String(16))
    risk_score: Mapped[float] = mapped_column(Float)
    policy_ids: Mapped[list] = mapped_column(JSON)
    evidence_json: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class PolicyVersionRecord(Base):
    """A frozen snapshot of the policy set, keyed by content hash so that
    historical decisions remain reproducible even after policies change
    (Section 7.9/7.10: decisions must record, and never retroactively alter,
    the policy version used)."""

    __tablename__ = "policy_versions"

    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    description: Mapped[str] = mapped_column(String(512), default="")
    policy_snapshot: Mapped[dict] = mapped_column(JSON)
