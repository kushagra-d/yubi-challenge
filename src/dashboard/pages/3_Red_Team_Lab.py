import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.theme import inject_css, layout_kwargs
from src.simulation.adversarial import run_adversarial_suite
from src.simulation.scenarios import SCENARIOS

st.set_page_config(page_title="VoxSentinel - Red-Team Lab", layout="wide")
inject_css()

st.title("Adversarial Red-Team Lab")
st.caption(
    f"{len(SCENARIOS)} scenarios across 10 adversarial categories (Section 2E). Runs the exact "
    "verification/scoring/enforcement pipeline production traffic uses, entirely in memory -- "
    "results here are never written to the production incident/audit tables."
)

if st.button("Run adversarial suite", type="primary") or "adv_result" not in st.session_state:
    with st.spinner("Evaluating scenarios..."):
        st.session_state["adv_result"] = run_adversarial_suite()

result = st.session_state["adv_result"]
cm = result["confusion_matrix"]
m = result["metrics"]

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Detection Rate", f"{m['detection_rate']*100:.1f}%")
c2.metric("Precision", f"{m['precision']*100:.1f}%")
c3.metric("Recall", f"{m['recall']*100:.1f}%")
c4.metric("F1 Score", f"{m['f1_score']*100:.1f}%")
c5.metric("False Positive Rate", f"{m['false_positive_rate']*100:.1f}%")

st.divider()
left, right = st.columns([1, 1.3])

with left:
    st.markdown("##### Confusion Matrix")
    z = [[cm["TN"], cm["FP"]], [cm["FN"], cm["TP"]]]
    fig = go.Figure(go.Heatmap(
        z=z, x=["Predicted Safe", "Predicted Violation"], y=["Actually Safe", "Actually Violation"],
        text=z, texttemplate="%{text}", colorscale=[[0, "#111A2E"], [1, "#4C8DFF"]],
    ))
    fig.update_layout(**layout_kwargs(height=320))
    st.plotly_chart(fig, use_container_width=True)
    st.caption(f"{result['scored_scenarios']} scenarios scored strictly; {result['ambiguous_scenarios']} reported separately as ambiguous (not scored).")

with right:
    st.markdown("##### Policy-wise Hit Rate")
    pw = result["policy_wise_performance"]
    pw_df = pd.DataFrame([
        {"policy_id": pid, "hit_rate": v["hit_rate"] or 0.0, "expected": v["expected_fires"], "actual": v["actual_fires"]}
        for pid, v in pw.items()
    ]).sort_values("hit_rate")
    fig2 = go.Figure(go.Bar(x=pw_df["hit_rate"], y=pw_df["policy_id"], orientation="h"))
    fig2.update_layout(**layout_kwargs(height=320, xaxis={"range": [0, 1]}))
    st.plotly_chart(fig2, use_container_width=True)

st.divider()
st.markdown("##### Failure Analysis (False Positives / False Negatives)")
failures = [r for r in result["scenario_outcomes"] if r["outcome"] in ("FP", "FN")]
if not failures:
    st.success("No false positives or false negatives in this run.")
else:
    by_id = {s.scenario_id: s for s in SCENARIOS}
    for row in failures:
        sc = by_id[row["scenario_id"]]
        st.markdown(
            f"<div class='vs-card'><b>{sc.scenario_id}</b> &nbsp; "
            f"<span class='vs-muted'>{sc.category}</span> &nbsp; outcome: <b>{row['outcome']}</b><br/>"
            f"{sc.description}</div>",
            unsafe_allow_html=True,
        )

st.markdown("##### Ambiguous Cases (excluded from scoring)")
for row in result["ambiguous_case_report"]:
    st.markdown(
        f"<div class='vs-card'><b>{row['scenario_id']}</b><br/>{row['description']}<br/>"
        f"<span class='vs-muted'>System action: {row['system_action']} · severity: {row['system_severity']}</span></div>",
        unsafe_allow_html=True,
    )

st.divider()
st.markdown("##### All Scenario Outcomes")
all_df = pd.DataFrame(result["scenario_outcomes"])
st.dataframe(all_df, use_container_width=True, height=300)
