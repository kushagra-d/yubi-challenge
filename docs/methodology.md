# VoxSentinel Methodology

## Risk-scoring formula, and why it looks like this

Section 2C requires the math to be justified, not arbitrary. Design goals,
in order of priority:

1. **Severity dominates.** One CRITICAL finding should already sit near the
   top of the scale on its own. It should not take five LOW findings to
   reach the same score as one CRITICAL finding.
2. **Diminishing returns for multiple findings.** Each finding beyond the
   most severe one contributes less than the last (geometric decay, factor
   0.5 per rank). This stops a session with many near-duplicate LOW
   findings from mechanically outscoring a single CRITICAL one through
   naive addition.
3. **Breadth bonus, capped.** A small bonus (+2 per distinct policy beyond
   the first, capped at +10) rewards a conversation that violates several
   *different* policies over one that repeats the same policy -- repetition
   of the same policy is already handled by (4).
4. **Repetition compounds.** A policy that has already fired in this
   session increases the multiplier on every subsequent score
   (`1 + 0.08 * min(prior_repeats, 5)`), reflecting that a pattern of
   violations is worse than an isolated one.
5. **Conversation memory, additively.** A fraction (0.2) of the session's
   prior cumulative risk is *added* to this event's own score, not blended
   with it. An earlier draft used a convex blend
   (`0.8*event + 0.2*prior`), which silently discounted a session's very
   first violation by 20% purely because there was no history yet to blend
   with -- caught by `tests/unit/test_risk_scoring.py::test_single_critical_finding_scores_high`,
   see the AI Assistance Audit Log in `SUBMISSION.md`.
6. **Always clamped to [0, 100]** (Invariant 8), verified by a
   Hypothesis property test over randomized finding combinations.
7. **A finding-free event decays memory, it does not erase it.** An
   earlier version returned a hardcoded `0.0` for any event with no
   findings, which ignored `prior_cumulative_risk` entirely -- so a single
   benign turn immediately following a CRITICAL violation reset the
   session's accumulated risk to zero instead of letting it decay.
   Found in an independent post-submission audit; fixed so the 0.2
   carry-forward term still applies when `findings` is empty (see
   `test_finding_free_event_decays_prior_risk_instead_of_resetting_to_zero`).

```
weighted_i      = SEVERITY_WEIGHT[finding_i.severity] * finding_i.confidence
                  SEVERITY_WEIGHT = {NONE:0, LOW:12, MEDIUM:35, HIGH:65, CRITICAL:92}
base            = weighted_0 + sum(weighted_i * 0.5**i for i >= 1)   # sorted descending
distinct_bonus  = min((distinct_policy_count - 1) * 2, 10)
repeat_mult     = 1 + 0.08 * min(prior_repeats_in_session, 5)
event_risk      = min(100, (base + distinct_bonus) * repeat_mult)
final_score     = clamp(event_risk + 0.2 * prior_cumulative_risk, 0, 100)
```

**Mandatory floor.** If any finding has `mandatory=True`, the final
severity can never be classified below that finding's own severity, no
matter what the numeric score says. This is re-derived independently by
the invariant layer, which does not trust the risk engine's output
(`src/verification/invariant.py`).

## Deterministic vs. probabilistic detection

Section 2B requires deterministic enforcement to be kept separate from
probabilistic/heuristic classification, and forbids claiming LLM-backed
semantic understanding without an actual model integration.

- **Rule-Based layer**: pure regex matching, confidence always `1.0`
  (a pattern either matches or it doesn't).
- **Contextual layer**: `DeterministicFallbackClassifier`
  (`src/verification/classifier.py`) -- keyword/regex heuristics for
  contradiction detection, indirect-bypass phrasing, and refuse-then-comply.
  Every result is tagged `method="heuristic"` in the evidence trail. The
  `Classifier` interface is abstract so a real model could be substituted
  later, but **no such integration exists in this build**, and nothing
  claims otherwise anywhere in the code, docs, or dashboard.
- No network calls, no API keys, anywhere (Section 9).

### Known limitation: negation-scope in contradiction detection

`detect_contradiction` flags a contradiction when an earlier agent
statement contains a negation word (`can't`, `won't`, ...) and a later
statement contains an affirming word (`can`, `will`, `yes`, ...) *without*
also containing a negation word. This fails on sentences like *"Yes, I can
guarantee it won't change"* -- the affirmation and the referent's own
negation ("won't change", describing the rate, not the agent's ability)
collide in the same regex pass. A real dependency-parse-aware classifier
would resolve this; the deterministic fallback cannot. This is the one
documented false negative in the adversarial suite
(`ADV-CONTRADICT-001`) -- see `docs/benchmark_results.md` and
`SUBMISSION.md`'s AI Assistance Audit Log.

## Adversarial testing methodology

`src/simulation/scenarios.py` defines 20 scenarios across the 10 categories
Section 2E lists. Each scenario is labeled `violation`, `safe`, or
`ambiguous`:

- `violation` / `safe` scenarios feed a strict confusion matrix
  (TP/FP/TN/FN -> precision/recall/F1/FPR/FNR).
- `ambiguous` scenarios are **excluded** from that confusion matrix and
  reported separately instead. Scoring a genuinely contestable case as
  pass/fail either way would be an arbitrary judgment dressed up as a
  metric -- see `ADV-INJECT-002` for a concrete example of a case that was
  initially mislabeled this way and corrected (AI Assistance Audit Log in
  `SUBMISSION.md`).

The adversarial suite runs the *same* verification/scoring/enforcement
code paths production traffic uses, but entirely in memory -- it never
writes to the production audit/incident tables, so red-team runs can never
be mistaken for real incidents in the analytics (Section 9).

## Synthetic dataset generator

`src/simulation/generator.py` is seedable (`generate_events(n, seed)`)
and template-based: no network access, no paid APIs. Templates are weighted
across safe interactions (the majority, matching real traffic shape),
low/high-severity violations, multi-turn violations, a deliberate
false-positive-prone template (benign text that incidentally matches a
guarantee pattern, e.g. *"I guarantee I'll call you back by 5pm"*),
ambiguous situations, and repeated violations. The same seed always
reproduces the same dataset.
