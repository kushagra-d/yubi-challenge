#!/usr/bin/env python3
"""Seeds a small, fast, deterministic demo dataset into the main database so
the dashboard has something to show immediately after `make run`. This is
intentionally small (a couple thousand calls) so it finishes in a few
seconds -- the full 100k-call benchmark is a separate script
(scripts/run_benchmark.py / `make benchmark`) that writes to its own
database and is not meant to run on every `make run`.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.db import init_db  # noqa: E402
from src.ingestion.service import process_event  # noqa: E402
from src.policies.registry import registry  # noqa: E402
from src.simulation.generator import generate_events  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    init_db()
    registry.ensure_seeded()

    events = generate_events(args.count, seed=args.seed)
    start = time.perf_counter()
    for i, event in enumerate(events, 1):
        process_event(event)
        if i % 500 == 0:
            print(f"  seeded {i}/{len(events)}")
    elapsed = time.perf_counter() - start
    print(f"Seeded {len(events)} synthetic calls in {elapsed:.2f}s ({len(events)/elapsed:.1f} events/sec).")


if __name__ == "__main__":
    main()
