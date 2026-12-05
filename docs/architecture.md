# VoxSentinel Architecture

## Layered design

VoxSentinel is a modular monolith (Section 3: "avoid unnecessary
microservices" -- a well-structured monolith that can actually be
demonstrated beats a distributed system that can't). Ten layers, each with
one responsibility and one direction of data flow:

```
Ingestion (API/batch)
   -> Conversation State Manager (turns ordered by turn_index, not arrival)
   -> Rule-Based Verification       (regex policies, single turn)
   -> Contextual Verification       (contradiction / bypass / refuse-then-comply, needs history)
   -> Conversation-Level Verification (repeated violations, category combinations)
   -> Risk Scoring                  (explainable 0-100 score)
   -> Enforcement & Escalation      (PASS / FLAG / ESCALATE / BLOCK)
   -> Invariant Verification        (independent floor check, can override Enforcement)
   -> Audit & Persistence           (one transaction per event)
   -> Analytics                     (read-side aggregation)
   -> Dashboard                     (Streamlit, reads Analytics + Audit directly)
```

Code layout mirrors this:

```
src/
  api/            FastAPI app: HTTP boundary only, no business logic
  ingestion/      composition root -- orchestrates verification -> scoring -> enforcement -> audit
  core/           shared models (Pydantic wire schemas + SQLAlchemy tables), config, DB session
  policies/       versioned policy definitions + registry (content-addressed snapshots)
  verification/   the four verification layers + the classifier interface
  scoring/        the risk-scoring formula
  enforcement/    action decision (PASS/FLAG/ESCALATE/BLOCK)
  audit/          persistence helpers (one transaction per event)
  analytics/      read-side queries for the dashboard
  simulation/     synthetic data generator, adversarial scenario bank + runner, safety replay
  dashboard/      Streamlit pages
```

## Why a modular monolith, not microservices

Sections 3 and 13 are explicit about this: time is limited, and a
distributed system that cannot be demonstrated end-to-end is worse than a
monolith that can. The API process and the dashboard process both import
the same `src/` packages directly and share one SQLite database file --
there is no internal network hop, no message queue, and no service mesh to
configure or debug under a deadline. The boundary that *does* matter (HTTP
ingestion vs. everything else) is still enforced: `src/api/app.py` contains
no verification/scoring/enforcement logic, only request/response wiring.

## Data flow for one event

1. **Validate.** `ConversationEventIn` (Pydantic) rejects malformed payloads
   before anything touches the database.
2. **Idempotency check.** `(event_id, policy_version)` is looked up first.
   A hit returns the stored decision unchanged -- no re-verification, no
   second enforcement action (Invariant 4/5).
3. **Persist turns.** Each turn is inserted keyed by `(session_id, turn_id)`;
   duplicates are silently skipped. All later reads of conversation history
   are ordered by `turn_index`, never by insertion order -- this is the
   entire mechanism behind out-of-order safety (Invariant 6).
4. **Verify.** `VerificationEngine.verify_event` runs rule-based and
   contextual checks turn-by-turn (with a *running* repeated-violation
   counter -- see `docs/methodology.md` for why that matters), then
   conversation-level category-combination checks over the whole session.
   The combination check only fires when *this* event newly completes a
   combination, not whenever one has ever been satisfied in the session --
   an earlier version lacked that guard and re-flagged every later event
   in an already-combined session, including wholly benign ones (found
   in an independent post-submission audit; regression-tested in
   `tests/integration/test_ingestion_pipeline.py`).
5. **Score.** `src/scoring/risk.py` turns the findings into one explainable
   0-100 number (formula in `docs/methodology.md`).
6. **Enforce.** `src/enforcement/engine.py` maps severity/score to an
   action. Mandatory high/critical findings force BLOCK/ESCALATE
   regardless of the numeric score.
7. **Check invariants.** `src/verification/invariant.py` independently
   re-derives the mandatory floor from the findings alone and overrides the
   proposed action if it's weaker than that floor. This step does not trust
   step 6's output -- it is the backstop, not a second opinion that can be
   outvoted.
8. **Persist atomically.** Decision, incident (if warranted), violation
   log entries, and conversation-state update all happen inside one
   SQLAlchemy transaction (`src/core/db.py:session_scope`). Any exception
   rolls back the whole thing -- no partial commits (Invariant 11).

## Deployment

Single `Dockerfile`, no Compose file (Section 3: "Docker Compose only if
genuinely necessary" -- it isn't, here). The container runs
`scripts/docker_entrypoint.sh`, which seeds a small demo dataset, then
starts `uvicorn` (port 8000) and `streamlit` (port 8501) as sibling
processes. Locally, `make run` does the same thing without Docker.

## Known architectural limitations

- **SQLite, single file.** Fine for a reproducible local demo and for the
  benchmark in `docs/benchmark_results.md`; a real 100k-calls/day deployment
  would move to a server-grade database (Postgres) and likely split the
  read-heavy analytics queries onto a replica.
- **Live Monitoring is pull-based.** There is no websocket/event-bus push
  path in this build; the dashboard re-queries on a button click. A
  production version would ingest through a queue (Kafka/SQS) and push
  decisions to the dashboard over a websocket.
- **No real NLU model.** Contextual verification uses a deterministic
  regex/keyword classifier, not an LLM (Section 2B explicitly forbids
  claiming otherwise without an actual integration). See
  `docs/methodology.md` for exactly what this does and doesn't catch.
