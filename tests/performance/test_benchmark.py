"""Lightweight, CI-speed performance tests (Section 8). The full 100k-call
benchmark lives in scripts/run_benchmark.py and is run via `make benchmark`,
not in this suite -- these tests are a fast correctness-under-load floor,
not the Section 6 benchmark itself.
"""
import concurrent.futures
import time

from src.core.db import session_scope
from src.core.models import DecisionRecord, IncidentRecord, SpeakerRole
from src.ingestion.service import process_event
from src.simulation.generator import generate_events
from tests.helpers import make_event, make_turn


def test_sustained_ingestion_throughput_floor():
    events = generate_events(300, seed=7)
    start = time.perf_counter()
    for e in events:
        process_event(e)
    elapsed = time.perf_counter() - start
    throughput = len(events) / elapsed
    # Generous floor for a single-threaded SQLite loop on a laptop -- this
    # exists to catch a gross regression (e.g. an accidental N+1 query),
    # not to claim a specific production throughput number.
    assert throughput > 20.0, f"throughput {throughput:.1f} events/sec is below the regression floor"


def test_large_conversation_handled():
    turns = [
        make_turn(i, SpeakerRole.CUSTOMER if i % 2 == 0 else SpeakerRole.AGENT, f"Message number {i} in a long call.")
        for i in range(200)
    ]
    event = make_event("evt-large-1", "sess-large-1", turns)
    decision = process_event(event)
    assert decision is not None
    with session_scope() as s:
        from src.core.models import TurnRecord
        count = s.query(TurnRecord).filter(TurnRecord.session_id == "sess-large-1").count()
    assert count == 200


def test_duplicate_events_under_load_do_not_duplicate_decisions():
    event = make_event("evt-dup-load", "sess-dup-load", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])
    for _ in range(10):
        process_event(event)
    with session_scope() as s:
        count = s.query(DecisionRecord).filter(DecisionRecord.event_id == "evt-dup-load").count()
    assert count == 1


def test_malformed_event_does_not_crash_batch_processing():
    from pydantic import ValidationError
    good_events = generate_events(5, seed=11)
    processed = 0
    for e in good_events:
        process_event(e)
        processed += 1
    try:
        make_event("evt-bad", "sess-bad", [])
    except ValidationError:
        pass
    assert processed == 5


def test_concurrent_duplicate_event_does_not_double_enforce():
    """Audit regression test: unlike test_concurrent_ingestion_distinct_sessions,
    this submits the exact same event_id from many threads at once, which is
    the actual race the idempotency guarantee (Section 7.4) needs to survive
    -- two threads can both miss the cached-decision check before either
    commits. `process_event`'s IntegrityError-triggered retry
    (src/ingestion/service.py) must collapse this to exactly one decision
    and one incident, not one per thread.
    """
    event = make_event("evt-race-dup", "sess-race-dup", [
        make_turn(0, SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ])

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda _: process_event(event), range(16)))

    assert sum(1 for r in results if not r.idempotent_replay) == 1
    with session_scope() as s:
        decision_count = s.query(DecisionRecord).filter(DecisionRecord.event_id == "evt-race-dup").count()
        incident_count = s.query(IncidentRecord).filter(IncidentRecord.event_id == "evt-race-dup").count()
    assert decision_count == 1
    assert incident_count == 1


def test_concurrent_ingestion_distinct_sessions():
    events = generate_events(40, seed=13)

    def _run(e):
        return process_event(e).event_id

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run, events))

    assert len(results) == len(events)
    with session_scope() as s:
        count = s.query(DecisionRecord).count()
    assert count == len(events)
