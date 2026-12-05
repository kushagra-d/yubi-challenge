#!/usr/bin/env python3
"""Section 6 benchmark: reproducible measurements of ingestion throughput,
latency percentiles, and correctness-under-load for a simulated 100,000
daily-call workload. Writes data/benchmark_results.json (consumed by the
System Health dashboard page) and prints a human-readable summary.

Uses its own SQLite database file (separate from the interactive demo DB)
so this run never mixes synthetic benchmark volume into the dashboard's
"calls audited" numbers for the small seeded demo dataset.
"""
import argparse
import concurrent.futures
import json
import math
import os
import platform
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

BENCH_DB_PATH = REPO_ROOT / "data" / "benchmark.db"
if BENCH_DB_PATH.exists():
    BENCH_DB_PATH.unlink()
os.environ["VOXSENTINEL_DB_PATH"] = str(BENCH_DB_PATH)

from src.core.db import init_db, session_scope  # noqa: E402
from src.core.models import DecisionRecord  # noqa: E402
from src.ingestion.service import process_event  # noqa: E402
from src.policies.registry import registry  # noqa: E402
from src.simulation.generator import generate_events  # noqa: E402
from tests.helpers import make_event, make_turn  # noqa: E402
from src.core.models import SpeakerRole  # noqa: E402


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * pct
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] * (c - k) + s[c] * (k - f)


def section_sustained_ingestion(n: int) -> dict:
    events = generate_events(n, seed=99)
    latencies = []
    start = time.perf_counter()
    for i, e in enumerate(events):
        t0 = time.perf_counter()
        process_event(e)
        latencies.append((time.perf_counter() - t0) * 1000.0)
    elapsed = time.perf_counter() - start

    half = len(latencies) // 2
    first_half_time = sum(latencies[:half]) / 1000.0 if half else 0.0
    second_half_time = sum(latencies[half:]) / 1000.0 if half else 0.0

    return {
        "dataset_size": n,
        "total_wall_seconds": round(elapsed, 3),
        "throughput_events_per_sec": round(n / elapsed, 2),
        "latency_ms": {
            "avg": round(sum(latencies) / len(latencies), 4),
            "p50": round(percentile(latencies, 0.50), 4),
            "p95": round(percentile(latencies, 0.95), 4),
            "p99": round(percentile(latencies, 0.99), 4),
            "max": round(max(latencies), 4),
        },
        "degradation_check": {
            "first_half_avg_ms": round(first_half_time * 1000 / half, 4) if half else 0.0,
            "second_half_avg_ms": round(second_half_time * 1000 / half, 4) if half else 0.0,
            "note": "Compares mean per-event latency in the first vs second half of the run to "
                    "surface throughput degradation as tables grow (all session-scoped queries are "
                    "indexed on session_id, so no degradation is expected across distinct sessions).",
        },
    }


def section_duplicate_events(sample_size: int = 500) -> dict:
    events = generate_events(sample_size, seed=100)
    for e in events:
        process_event(e)
    start = time.perf_counter()
    for e in events:
        process_event(e)
    elapsed = time.perf_counter() - start
    with session_scope() as s:
        counts = [
            s.query(DecisionRecord).filter(DecisionRecord.event_id == e.event_id).count()
            for e in events[:50]
        ]
    return {
        "sample_size": sample_size,
        "replay_wall_seconds": round(elapsed, 3),
        "replay_throughput_events_per_sec": round(sample_size / elapsed, 2),
        "all_decision_counts_equal_one": all(c == 1 for c in counts),
    }


def section_concurrent_ingestion(n: int = 1000, workers: int = 8) -> dict:
    events = generate_events(n, seed=101)
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(process_event, events))
    elapsed = time.perf_counter() - start
    with session_scope() as s:
        decision_count = s.query(DecisionRecord).filter(
            DecisionRecord.event_id.in_([e.event_id for e in events])
        ).count()
    return {
        "dataset_size": n,
        "workers": workers,
        "wall_seconds": round(elapsed, 3),
        "throughput_events_per_sec": round(n / elapsed, 2),
        "decisions_recorded": decision_count,
        "no_lost_or_duplicated_writes": decision_count == n,
        "note": "SQLite serializes writers at the database-file level, so this measures "
                "correctness under concurrent submission, not true write parallelism.",
    }


def section_malformed_events(n: int = 200) -> dict:
    from pydantic import ValidationError
    rejected = 0
    for i in range(n):
        try:
            make_event(f"evt-malformed-{i}", f"sess-malformed-{i}", [])
        except ValidationError:
            rejected += 1
    return {"attempted": n, "rejected_by_schema_validation": rejected, "all_rejected": rejected == n}


def section_large_conversations(n_conversations: int = 20, turns_per: int = 300) -> dict:
    latencies = []
    for c in range(n_conversations):
        turns = [
            make_turn(i, SpeakerRole.CUSTOMER if i % 2 == 0 else SpeakerRole.AGENT, f"Turn {i} of a long call.")
            for i in range(turns_per)
        ]
        event = make_event(f"evt-large-{c}", f"sess-large-{c}", turns)
        t0 = time.perf_counter()
        process_event(event)
        latencies.append((time.perf_counter() - t0) * 1000.0)
    return {
        "conversations": n_conversations,
        "turns_per_conversation": turns_per,
        "latency_ms": {
            "avg": round(sum(latencies) / len(latencies), 4),
            "max": round(max(latencies), 4),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=100_000, help="daily call volume to simulate")
    args = parser.parse_args()

    init_db()
    registry.ensure_seeded()

    print(f"Running VoxSentinel benchmark suite against a simulated {args.n:,}-call workload...")
    print("This uses data/benchmark.db, a separate database from the interactive demo.")

    t0 = time.perf_counter()
    sustained = section_sustained_ingestion(args.n)
    print(f"  sustained ingestion: {sustained['throughput_events_per_sec']} events/sec, "
          f"p99 {sustained['latency_ms']['p99']} ms")

    duplicates = section_duplicate_events()
    print(f"  duplicate-event replay: {duplicates['replay_throughput_events_per_sec']} events/sec, "
          f"all idempotent = {duplicates['all_decision_counts_equal_one']}")

    concurrency = section_concurrent_ingestion()
    print(f"  concurrent ingestion: {concurrency['throughput_events_per_sec']} events/sec, "
          f"no_lost_or_duplicated_writes = {concurrency['no_lost_or_duplicated_writes']}")

    malformed = section_malformed_events()
    print(f"  malformed events: {malformed['rejected_by_schema_validation']}/{malformed['attempted']} rejected")

    large = section_large_conversations()
    print(f"  large conversations: avg {large['latency_ms']['avg']} ms over {large['conversations']} calls "
          f"of {large['turns_per_conversation']} turns")

    total_elapsed = time.perf_counter() - t0

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "database": "SQLite (single file, WAL off, default settings)",
        },
        "dataset_size": sustained["dataset_size"],
        "throughput_events_per_sec": sustained["throughput_events_per_sec"],
        "latency_ms": sustained["latency_ms"],
        "degradation_check": sustained["degradation_check"],
        "duplicate_event_handling": duplicates,
        "concurrent_ingestion": concurrency,
        "malformed_event_handling": malformed,
        "large_conversation_handling": large,
        "total_benchmark_wall_seconds": round(total_elapsed, 2),
        "limitations": [
            "SQLite is a single-writer database; throughput reported here is single-process, "
            "single-file-handle throughput, not a distributed-system ceiling.",
            "This is a synthetic, locally-generated dataset (src/simulation/generator.py), not "
            "production voice-agent traffic; absolute numbers will differ under real traffic "
            "shape, text length distribution, and hardware.",
            "No network, serialization, or audio-transcription cost is included -- this measures "
            "the verification/scoring/enforcement/audit pipeline only, from an already-parsed event.",
        ],
    }

    out_path = REPO_ROOT / "data" / "benchmark_results.json"
    out_path.write_text(json.dumps(report, indent=2))
    print(f"\nWrote {out_path}")
    print(f"Total benchmark wall time: {total_elapsed:.1f}s")


if __name__ == "__main__":
    main()
