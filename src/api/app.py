"""API / Ingestion Layer (Section 3.1). FastAPI app exposing event
ingestion, incident/audit queries, analytics, policy versioning, adversarial
testing, and safety replay.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from src.analytics import metrics as analytics
from src.core.db import init_db
from src.core.models import ConversationEventIn, DecisionOut
from src.ingestion.service import process_event
from src.policies.registry import registry
from src.simulation.adversarial import run_adversarial_suite
from src.simulation.replay import replay_session


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    registry.ensure_seeded()
    yield


app = FastAPI(title="VoxSentinel", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok", "policy_version": registry.latest_version()}


@app.post("/events", response_model=DecisionOut)
def ingest_event(event: ConversationEventIn):
    try:
        return process_event(event)
    except Exception as exc:  # pragma: no cover - defensive boundary
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/events/batch", response_model=list[DecisionOut])
def ingest_batch(events: list[ConversationEventIn]):
    out = []
    for event in events:
        out.append(process_event(event))
    return out


@app.get("/incidents")
def list_incidents(limit: int = Query(50, le=1000), severity: str | None = None):
    return analytics.recent_incidents(limit=limit, severity=severity)


@app.get("/incidents/{session_id}/timeline")
def incident_timeline(session_id: str):
    return analytics.conversation_timeline(session_id)


@app.get("/analytics/summary")
def analytics_summary():
    return analytics.summary()


@app.get("/policies/versions")
def policy_versions():
    return registry.list_versions()


@app.get("/policies/current")
def policy_current():
    version, policies = registry.get_policies()
    return {
        "version": version,
        "policies": [
            {
                "policy_id": p.policy_id, "category": p.category, "description": p.description,
                "severity": p.severity.value, "mandatory": p.mandatory, "layer": p.layer,
            }
            for p in policies
        ],
    }


@app.get("/policies/diff")
def policy_diff(version_a: str, version_b: str):
    return registry.diff_versions(version_a, version_b)


class AdversarialRunRequest(BaseModel):
    policy_version: str | None = None


@app.post("/adversarial/run")
def adversarial_run(req: AdversarialRunRequest):
    return run_adversarial_suite(policy_version=req.policy_version)


class ReplayRequest(BaseModel):
    session_id: str
    policy_version: str | None = None


@app.post("/replay")
def replay(req: ReplayRequest):
    return replay_session(req.session_id, policy_version=req.policy_version)
