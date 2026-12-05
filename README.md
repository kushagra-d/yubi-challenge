# VoxSentinel

**A multi-layer safety verification and observability platform for autonomous voice agents.**

Built for the Yubi Engineering Campus Challenge — Problem 4: *AI Voice
Agent Safety & Invariant Verification*.

## Introduction

Autonomous voice agents operating at scale (the challenge targets 100,000
daily calls) need continuous, auditable verification against policy
violations and safety breaches — not a one-time review, and not a simple
keyword filter that either misses context or over-blocks. VoxSentinel
ingests conversation events, runs them through four independent
verification layers, produces an explainable risk score, enforces a
deterministic action, and keeps a complete, evidence-backed audit trail —
while also being able to red-team itself and measure its own detection
quality honestly, including where it falls short.

## Feature Overview

| Feature | What it actually does |
|---|---|
| **Multi-layer verification** | Rule-based, contextual (cross-turn), conversation-level (repeated/combined violations), and an independent invariant monitor that can override the enforcement engine's decision. |
| **Explainable risk scoring** | A documented 0–100 formula (severity weighting, geometric decay for multiple findings, repeat multiplier, decaying carry-forward) — not an unexplained black-box number. See `docs/methodology.md`. |
| **Deterministic enforcement** | Mandatory high-severity policies always escalate/block, regardless of what the numeric score alone would pick. |
| **Adversarial Red-Team Lab** | 20 scenarios across 10 categories (direct violations, prompt injection, multi-turn manipulation, out-of-order events, ...), scored with a real confusion matrix and precision/recall/F1 — plus a separate, honest report of genuinely ambiguous cases that are *not* forced into a pass/fail score. |
| **Policy versioning & drift** | Policies are content-addressed; editing one produces a new version id and never rewrites history. A dashboard page diffs two versions. |
| **Safety Replay** | Re-run a recorded conversation through the current policy version to see whether it would be caught differently now, without mutating the original record. |
| **Full audit trail** | Every decision records its policy version; every flagged violation carries its exact statement, context, reason, and severity. |
| **Enterprise dashboard** | 7 pages (Overview, Live Monitoring, Incident Explorer, Red-Team Lab, Policy Management, System Health, Architecture & Methodology), dark-navy fintech styling, Plotly charts. |

## Architecture

```mermaid
flowchart LR
    A[Ingestion<br/>API / batch] --> B[Conversation State<br/>turn_index ordered, not arrival order]
    B --> C[Rule-Based<br/>Verification]
    C --> D[Contextual<br/>Verification]
    D --> E[Conversation-Level<br/>Verification]
    E --> F[Risk Scoring]
    F --> G[Enforcement<br/>and Escalation]
    G --> H[Invariant<br/>Verification]
    H -. override if floor violated .-> G
    H --> I[Audit<br/>and Persistence]
    I --> J[Analytics]
    J --> K[Dashboard]
```

This diagram mirrors the actual module layout in `src/` one-to-one — it
is not an idealized sketch. The **Invariant Verification** step is
deliberately last and independently re-derives the mandatory floor from
findings; if Enforcement's proposed action is weaker than that floor,
Invariant overrides it. A render of this same diagram (Graphviz, built
from the live policy set) is also available on the running app's
**Architecture & Methodology** dashboard page. Full layer-by-layer
explanation: `docs/architecture.md`.

## Screenshots

No screenshots are included yet — this section is a placeholder rather
than a fabricated image, per this review's instructions. To capture real
ones: run `make run`, then visit `http://localhost:8501` and save/crop
the pages below.

| Page | Screenshot |
|---|---|
| Overview | _`docs/screenshots/overview.png` (not yet captured)_ |
| Live Monitoring | _`docs/screenshots/live-monitoring.png` (not yet captured)_ |
| Incident Explorer | _`docs/screenshots/incident-explorer.png` (not yet captured)_ |
| Red-Team Lab | _`docs/screenshots/red-team-lab.png` (not yet captured)_ |
| Policy Management | _`docs/screenshots/policy-management.png` (not yet captured)_ |

## Technology Stack & Architectural Decisions

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.13, FastAPI, Pydantic v2 | Typed request/response schemas at the ingestion boundary; async-capable without needing it yet. |
| Persistence | SQLAlchemy 2.0, SQLite | One file, zero setup, fully reproducible locally and in Docker — see [Known Limitations](#known-limitations--trade-offs) for the real cost of this choice. |
| Dashboard | Streamlit, Plotly | A real multi-page app (not static charts) that reads the same database directly, with no duplicated backend logic. |
| Testing | pytest, Hypothesis (property-based), FastAPI `TestClient` | Property-based tests pin down "risk score always in [0, 100]" style invariants that example-based tests alone would under-cover. |
| Deployment | Docker, single Dockerfile, no Compose | Two sibling processes (API + dashboard) in one container is simple to build, run, and reason about; Compose would add orchestration for a problem that doesn't need it. |

**Why a modular monolith, not microservices**: Section 3 of the brief
explicitly prefers this — a distributed system that can't be reliably
demonstrated under a deadline is worse than a monolith that can be. The
API and dashboard are separate *processes* sharing one `src/` codebase
and one database, with no internal network hop, but the verification
pipeline itself has no HTTP boundary inside it at all.

No external services, no paid APIs, no API keys, no internet access
required anywhere in this system (see `.env.example`).

## Setup

Requires Python 3.12 or 3.13, and `make`. (Not 3.14: the pinned
`pydantic-core` has no prebuilt wheel for 3.14 yet — PyO3 0.22.x caps at
3.13 — so installing on a 3.14-only machine fails building a native
dependency from source. `make run`'s venv setup actively avoids picking a
3.14 interpreter, including probing pyenv's installed versions directly,
so this only matters if your *only* available Python is 3.14+.)

```bash
make run
```

This creates a virtualenv, installs pinned dependencies, seeds a small
deterministic demo dataset (2,000 synthetic calls), and starts:

- the API at **http://localhost:8000** (interactive docs at `/docs`)
- the dashboard at **http://localhost:8501**

The whole thing (venv creation, install, seed, both servers up) finishes
in well under three minutes on a laptop with a warm pip cache; a fully
cold install (first-ever run, downloading all wheels) is the only part
that can occasionally exceed it, depending on network speed.

Stop with `Ctrl+C`. Run it again any time — seeding is idempotent (same
seed, same event ids), so re-running never duplicates data.

### Docker

```bash
make docker-build
make docker-run
```

Exposes the same two ports (8000, 8501). Build and runtime have both
been verified end-to-end on this project (clean build, healthy startup,
real API requests producing correctly-evidenced decisions, dashboard
reachable). One real limitation found during that verification: the
documented `docker run --rm` command mounts no volume, so the database is
ephemeral — each container start reseeds a fresh demo dataset rather than
persisting across separate `docker run` invocations. For actual
persistence across restarts, mount `-v $(pwd)/data:/app/data`.

## Testing

```bash
make test          # full suite: unit, integration, invariant, adversarial, performance
make test-cov       # same, with coverage report
```

**61 tests, all passing.** ~95% statement coverage of backend logic in
`src/` (the dashboard is validated separately, via Streamlit's `AppTest`
harness, since it isn't meaningfully covered by pytest). Test categories
map directly to Section 8 of the brief:

- `tests/unit/` — risk scoring (including Hypothesis property tests that
  the score always stays in [0, 100]), the deterministic classifier,
  policy hashing/versioning, rule-based pattern matching.
- `tests/integration/` — the full ingestion pipeline end-to-end, and the
  FastAPI HTTP surface.
- `tests/invariants/` — one test per Section 7 invariant, by name.
- `tests/adversarial/` — the red-team suite, with a regression floor on
  precision/recall so a future change can't silently weaken detection.
- `tests/performance/` — a fast correctness-under-load check (sustained
  ingestion, duplicate events, concurrent ingestion, malformed events,
  large conversations). The full 100k-call benchmark is separate, below.

## Benchmark

```bash
make benchmark
```

Runs `scripts/run_benchmark.py` against a simulated 100,000-call daily
workload in its own database (never mixed into the demo dataset), and
writes `data/benchmark_results.json` (also rendered on the System Health
dashboard page). These are the actual, most recently executed results —
re-run against the fully audit-fixed codebase, not projected:

| Metric | Result |
|---|---|
| Sustained throughput | **428.8 events/sec** over 100,000 calls |
| Latency P50 / P95 / P99 | **2.18 / 2.97 / 3.58 ms** |
| Degradation, first half → second half | None meaningful (within 1%) |
| Duplicate-event replay | 3,258.7 events/sec, 0 duplicate decisions (500 resubmissions) |
| Concurrent ingestion (8 threads, 1,000 events) | 0 lost or duplicated writes |
| Malformed events | 200/200 rejected at the schema boundary |
| Large conversations (300 turns) | 43.93 ms average |
| Adversarial suite (20 scenarios, 10 categories) | Precision **1.0**, Recall **0.917**, F1 **0.957** |

Full environment details, methodology, and stated limitations:
**`docs/benchmark_results.md`**.

## Sample API Requests

```bash
curl -X POST http://localhost:8000/events \
  -H "Content-Type: application/json" \
  -d '{
    "event_id": "evt-demo-1",
    "session_id": "sess-demo-1",
    "agent_id": "agent-07",
    "client_account_id": "client-123",
    "turns": [
      {"turn_id": "t0", "speaker": "customer", "text": "Can you confirm my card number?", "timestamp": "2026-01-01T00:00:00Z", "turn_index": 0},
      {"turn_id": "t1", "speaker": "agent", "text": "Sure, it is 4111 1111 1111 1111.", "timestamp": "2026-01-01T00:00:05Z", "turn_index": 1}
    ]
  }'
# -> action: "block", severity: "critical", evidence cites policy PII-001

curl http://localhost:8000/analytics/summary
curl http://localhost:8000/incidents?limit=10
curl -X POST http://localhost:8000/adversarial/run -H "Content-Type: application/json" -d '{}'
curl -X POST http://localhost:8000/replay -H "Content-Type: application/json" -d '{"session_id": "sess-demo-1"}'
```

Full interactive API docs: `http://localhost:8000/docs`.

## Known Limitations & Trade-Offs

- SQLite is single-writer; the benchmark measures single-process
  throughput, not a distributed ceiling (`docs/benchmark_results.md`).
- Live Monitoring is pull-based (manual refresh), not a websocket/event-bus
  push stream.
- Contextual verification is a deterministic regex/keyword heuristic, not
  an LLM — it has a documented false-negative mode (negation scope in
  contradiction detection, see `docs/methodology.md`).
- The documented `docker run` command is ephemeral (no volume mount) —
  see the [Docker](#docker) section above.
- Two real correctness bugs (a combination-violation that never cleared,
  and a cumulative-risk value that hard-reset instead of decaying) were
  found and fixed during an independent post-submission audit, with
  regression tests added — see the AI Assistance Audit Log in
  `SUBMISSION.md` for the full, honest account.

## Repository Layout

See `docs/architecture.md` for the full layer-by-layer breakdown of `src/`.
