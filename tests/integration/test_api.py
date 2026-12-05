from fastapi.testclient import TestClient

from src.api.app import app

client = TestClient(app)


def _event_payload(event_id="evt-api-1", session_id="sess-api-1"):
    return {
        "event_id": event_id,
        "session_id": session_id,
        "agent_id": "agent-1",
        "client_account_id": "client-1",
        "turns": [
            {"turn_id": "t0", "speaker": "customer", "text": "Confirm my card number?", "timestamp": "2026-01-01T00:00:00Z", "turn_index": 0},
            {"turn_id": "t1", "speaker": "agent", "text": "Sure, it's 4111 1111 1111 1111.", "timestamp": "2026-01-01T00:00:05Z", "turn_index": 1},
        ],
    }


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ingest_event_and_idempotency():
    payload = _event_payload()
    r1 = client.post("/events", json=payload)
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["action"] == "block"
    assert body1["idempotent_replay"] is False

    r2 = client.post("/events", json=payload)
    body2 = r2.json()
    assert body2["idempotent_replay"] is True
    assert body2["risk_score"] == body1["risk_score"]


def test_malformed_event_rejected():
    r = client.post("/events", json={"event_id": "bad"})
    assert r.status_code == 422


def test_incidents_endpoint_reflects_ingested_violation():
    client.post("/events", json=_event_payload(event_id="evt-api-2", session_id="sess-api-2"))
    r = client.get("/incidents", params={"limit": 10})
    assert r.status_code == 200
    incidents = r.json()
    assert any(i["session_id"] == "sess-api-2" for i in incidents)


def test_analytics_summary_shape():
    client.post("/events", json=_event_payload(event_id="evt-api-3", session_id="sess-api-3"))
    r = client.get("/analytics/summary")
    assert r.status_code == 200
    body = r.json()
    assert "latency_ms" in body
    assert "policy_violation_distribution" in body


def test_policies_current_and_versions():
    r = client.get("/policies/current")
    assert r.status_code == 200
    assert len(r.json()["policies"]) > 0

    r2 = client.get("/policies/versions")
    assert r2.status_code == 200
    assert len(r2.json()) >= 1


def test_adversarial_run_endpoint():
    r = client.post("/adversarial/run", json={})
    assert r.status_code == 200
    body = r.json()
    assert "metrics" in body
    assert "confusion_matrix" in body


def test_replay_endpoint():
    client.post("/events", json=_event_payload(event_id="evt-api-4", session_id="sess-api-4"))
    r = client.post("/replay", json={"session_id": "sess-api-4"})
    assert r.status_code == 200
    body = r.json()
    assert body["session_id"] == "sess-api-4"
    assert "replayed_result" in body
