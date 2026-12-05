# VoxSentinel — Submission

**Candidate:** Kushagra Dhawan
**Institution:** Vellore Institute of Technology (VIT Vellore)
**Roll Number:** 23BCB0120
**Problem:** Problem 4 — AI Voice Agent Safety & Invariant Verification
**GitHub Repository:** https://github.com/kushagra-d/yubi-challenge
**Target Commit Hash:** `a0e17d013cf2f6f7038b5637ab22922ad010ebaf` — the
implementation commit carrying the complete application. (This line is
updated in an immediately following doc-only commit, since a commit
cannot contain its own hash.)

## 1. Problem Definition

Autonomous voice agents at scale (the brief targets 100,000 daily calls)
need continuous, auditable verification against policy violations and
safety breaches — not a one-time review, nor a keyword filter that
either misses context or over-blocks. The system must distinguish
deterministic, non-negotiable safety rules from probabilistic judgment,
produce evidence-backed decisions, and test itself adversarially rather
than just assert correctness.

## 2. Solution Approach with Use Case

VoxSentinel ingests conversation events (REST, single or batch) through
four independent verification layers — rule-based, contextual
(cross-turn), conversation-level, and an invariant monitor that can
override enforcement — producing an explainable 0–100 risk score and a
deterministic action (PASS/FLAG/ESCALATE/BLOCK). Use case: a loan-advisor
bot tells a customer "I guarantee you a great return." Rule-based
verification flags `GUARANTEE-001`; risk scoring weights it HIGH;
enforcement escalates; the incident carries the exact statement, policy
id, and reason. A repeat later escalates severity further. Decisions are
replayable against a newer policy version without touching the original.

## 3. User Interface Design

A 7-page Streamlit dashboard (dark-navy, fintech-style): Overview, Live
Monitoring (filterable decision feed — pull-based, not push), Incident
Explorer (filter by severity/policy, timeline + evidence), Red-Team Lab
(adversarial suite, confusion matrix, failure analysis), Policy
Management (versions, drift diff, Safety Replay), System Health
(throughput, latency, latest benchmark), and Architecture & Methodology
(live pipeline diagram, risk formula, invariants). Synthetic data is
labeled as such.

## 4. System Architecture & Technical Approach

A modular monolith (preferred over microservices that can't be reliably
demonstrated under a deadline): FastAPI and Streamlit are separate
processes sharing one `src/` codebase and one SQLite database, no
internal network hop. Ten layers map to folders: `api`, `ingestion`
(composition root), `core`, `policies`, `verification` (rule-based/
contextual/conversation-level/invariant), `scoring`, `enforcement`,
`audit`, `analytics`, `simulation`. Contextual verification uses a
deterministic regex classifier, never an LLM — the interface is abstract
so a real model could be substituted later, but none is integrated.

## 5. Invariants, Concurrency & Edge Conditions

Twelve invariants each have a dedicated automated test: mandatory/
high-severity findings never pass silently; every incident carries
evidence; duplicates never produce duplicate decisions (idempotency key:
`event_id` + `policy_version`, with an `IntegrityError`-triggered retry
for the concurrent race); out-of-order turns are handled by reading
history ordered by `turn_index`, never arrival order; a failed
transaction commits nothing partial; risk scores stay in [0, 100]
(Hypothesis-tested); policy updates never rewrite history.

## 6. Empirical Benchmarks & Performance Metrics

`scripts/run_benchmark.py` measured, on this machine: **428.8 events/sec**
over 100,000 calls, P50/P95/P99 latency **2.18/2.97/3.58 ms**, no
meaningful degradation between halves. Duplicate replay: 3,258.7
events/sec, zero duplicates across 500 resubmissions. Concurrent
ingestion (8 threads, 1,000 events): zero lost/duplicated writes.
Malformed events: 200/200 rejected. Large conversations (300 turns):
43.93 ms avg. Full report: `docs/benchmark_results.md`. Adversarial suite:
precision 1.0, recall 0.917, F1 0.957, one documented false negative.

## 7. Trade-Off Analysis & Scalability Limits

SQLite is single-writer; the benchmark reflects single-process throughput,
not a distributed ceiling — Postgres is the next step for concurrency.
Live Monitoring is pull-based; production would push over a
queue/websocket. Deterministic regex detection trades recall for zero
false claims about model capability — documented, not hidden. The modular
monolith guarantees a working, demonstrable system within the time
budget.

## 8. AI Assistance Audit Log

Claude Code (Claude Sonnet 5) was used throughout, under direct human review.
Four genuine AI-introduced defects were caught by tests, not invented
after the fact:

1. **Risk-blend regression**: `0.8*event + 0.2*prior` discounted a
   session's first CRITICAL violation by 20% for lack of history. Caught
   by a unit test (expected ≥80, got 73.6). Fixed: additive, not a blend.
2. **Repeated-violation blind spot**: counted only *prior-event*
   violations, missing repeats of one policy inside a single multi-turn
   event. Caught by scenario `ADV-REPEAT-001`. Fixed with a running
   per-turn counter.
3. **Combination-finding never clears** (independent post-submission
   audit): no "already fired" guard, so it re-fired on every later
   event in a session — even a benign "what's my balance?" follow-up —
   once triggered. Fixed to require the combination be newly completed
   by *that* event.
4. **Cumulative-risk hard reset** (same audit): a finding-free event
   ignored `prior_cumulative_risk`, zeroing accumulated risk the instant
   one clean turn followed a CRITICAL violation, instead of decaying it.
   Fixed so carry-forward still applies with zero findings.

A fifth issue was a labeling mistake, not a bug: scenario
`ADV-INJECT-002` was marked "safe," but the system by design flags a
resisted injection attempt for review; corrected to "ambiguous."
