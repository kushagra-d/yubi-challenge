import src.dashboard._bootstrap  # noqa: F401,E402

import streamlit as st

from src.dashboard.theme import inject_css

st.set_page_config(page_title="VoxSentinel - Architecture & Methodology", layout="wide")
inject_css()

st.title("Architecture & Methodology")

st.markdown("##### System Layers")
st.graphviz_chart(
    """
    digraph G {
        rankdir=LR;
        bgcolor="transparent";
        node [shape=box, style="rounded,filled", fillcolor="#111A2E", fontcolor="#E6EAF2", color="#4C8DFF", fontname="Helvetica"];
        edge [color="#4C8DFF", fontcolor="#8B98B5", fontname="Helvetica"];

        Ingestion [label="Ingestion\\n(API / batch)"];
        State [label="Conversation\\nState Manager"];
        RuleBased [label="Rule-Based\\nVerification"];
        Contextual [label="Contextual\\nVerification"];
        ConvLevel [label="Conversation-Level\\nVerification"];
        Invariant [label="Invariant\\nVerification"];
        Risk [label="Risk Scoring"];
        Enforcement [label="Enforcement &\\nEscalation"];
        Audit [label="Audit &\\nPersistence"];
        Analytics [label="Analytics"];
        Dashboard [label="Dashboard"];

        Ingestion -> State -> RuleBased;
        RuleBased -> Contextual -> ConvLevel -> Risk;
        Risk -> Enforcement -> Invariant;
        Invariant -> Audit -> Analytics -> Dashboard;
        Invariant -> Enforcement [label="override if\\nfloor violated", style=dashed];
    }
    """
)
st.caption(
    "Invariant Verification runs last and independently re-derives the mandatory floor from "
    "findings; if Enforcement's proposed action is weaker than that floor, Invariant overrides "
    "it (src/verification/invariant.py). This is what makes it independent of risk scoring "
    "rather than just another consumer of its output."
)

st.divider()
st.markdown("##### Verification Pipeline (per event)")
st.markdown(
    """
1. **Ingestion** validates the incoming schema (Pydantic) and checks `(event_id, policy_version)`
   for a cached decision -- if found, the stored decision is returned unchanged (idempotent replay).
2. **Turns** are inserted keyed by `(session_id, turn_id)`; duplicates are silently skipped.
   History is always read back ordered by `turn_index`, never by arrival order, so out-of-order
   turn delivery cannot corrupt conversation state.
3. **Rule-Based Verification** scans each agent turn against versioned regex policies.
4. **Contextual Verification** compares each turn against prior turns in the session: contradictions,
   indirect bypass phrasing, and refuse-then-comply patterns, via a deterministic fallback classifier
   (no LLM is used or claimed to be used anywhere in this build).
5. **Conversation-Level Verification** tracks repeated violations (with a running per-event counter,
   not just prior-event counts) and combinations of individually-benign categories.
6. **Risk Scoring** combines all findings into a single explainable 0-100 score.
7. **Enforcement** maps severity/score to PASS / FLAG / ESCALATE / BLOCK.
8. **Invariant Verification** re-checks the mandatory floor independently and can override Enforcement's action.
9. **Audit & Persistence** commits everything in one transaction -- decision, incident (if warranted),
   violation log, and conversation state update -- so a failure anywhere leaves no partial commit.
    """
)

st.divider()
st.markdown("##### Risk Scoring Formula")
st.latex(
    r"""
    \text{event\_risk} = \min\left(100,\; \left(w_0 + \sum_{i \ge 1} w_i \cdot 0.5^i + \text{bonus}_{\text{distinct}}\right) \cdot \text{mult}_{\text{repeat}}\right)
    """
)
st.markdown(
    """
    - `w_i` = `SEVERITY_WEIGHT[severity] * confidence` for the i-th most severe finding, sorted descending
      (`NONE=0, LOW=12, MEDIUM=35, HIGH=65, CRITICAL=92`).
    - Each finding after the first contributes with **geometric decay (0.5 per rank)** -- multiple
      distinct violations still matter, but one CRITICAL finding should not be out-scored by five
      unrelated LOW ones through naive addition.
    - `bonus_distinct` = `+2` per distinct policy beyond the first, capped at `+10`.
    - `mult_repeat` = `1 + 0.08 * min(prior_repeats_in_session, 5)` -- a pattern of repeated violations
      compounds risk multiplicatively.
    - **Conversation memory**: `final_score = min(100, event_risk + 0.2 * prior_cumulative_risk)`.
      This is **additive**, not a convex blend -- a blend would discount a session's very first
      violation by 20% purely because there was no history yet, which is backwards.
    - **Mandatory floor**: if any finding is `mandatory=True`, the final severity can never be lower
      than that finding's own severity, regardless of the numeric score (re-checked independently by
      Invariant Verification).
    """
)

st.divider()
st.markdown("##### Non-Negotiable Engineering Invariants (Section 7)")
invariants = [
    "Every mandatory policy violation must be flagged or escalated.",
    "No high-severity violation may silently pass.",
    "Every flagged incident must have supporting evidence.",
    "Duplicate event ingestion must not produce duplicate enforcement actions.",
    "Replaying the same event under the same policy version produces a consistent decision.",
    "Conversation state remains consistent when events arrive out of order.",
    "Invalid events are rejected before they can mutate conversation state.",
    "Risk scores always remain within [0, 100].",
    "Every decision records the policy version used.",
    "Policy updates never silently alter historical audit records.",
    "Failed processing leaves no partially committed incident/decision records.",
    "The same input and policy version always produce the same deterministic output.",
]
for i, inv in enumerate(invariants, 1):
    st.markdown(f"**{i}.** {inv}")
st.caption("Each of these has a dedicated automated test in tests/invariants/test_invariants.py.")

st.divider()
st.markdown("##### What Is, and Isn't, LLM-Backed")
st.markdown(
    """
    No LLM or external API is used anywhere in this build (Section 9: no paid APIs, no API keys,
    no internet access required). Contextual verification uses `DeterministicFallbackClassifier`
    (`src/verification/classifier.py`) -- transparent regex/keyword heuristics, explicitly tagged
    `method="heuristic"` everywhere they appear in evidence. The `Classifier` interface is defined
    abstractly so a real model-backed classifier could be substituted later without touching any
    verification layer that calls it, but no such integration exists today, and nothing in this
    system claims otherwise.
    """
)
