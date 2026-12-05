import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import streamlit as st

from src.analytics import metrics as analytics
from src.dashboard.theme import action_badge, inject_css, severity_badge, simulated_data_banner

st.set_page_config(page_title="VoxSentinel - Incident Explorer", layout="wide")
inject_css()

st.title("Incident Explorer")
simulated_data_banner()

incidents = analytics.recent_incidents(limit=500)
if not incidents:
    st.info("No incidents recorded yet. Run `make seed` or ingest events via the API.")
    st.stop()

df = pd.DataFrame(incidents)
df["created_at"] = pd.to_datetime(df["created_at"])

all_policies = sorted({pid for row in df["policy_ids"] for pid in row})

f1, f2, f3 = st.columns(3)
severity_filter = f1.multiselect("Severity", sorted(df["severity"].unique()), default=list(sorted(df["severity"].unique())))
policy_filter = f2.multiselect("Policy", all_policies)
session_search = f3.text_input("Search session ID")

view = df[df["severity"].isin(severity_filter)]
if policy_filter:
    view = view[view["policy_ids"].apply(lambda ids: any(p in ids for p in policy_filter))]
if session_search:
    view = view[view["session_id"].str.contains(session_search, case=False, na=False)]

st.caption(f"{len(view)} incidents match the current filters (of {len(df)} total).")

left, right = st.columns([1, 1.4])

with left:
    st.markdown("##### Incidents")
    for _, row in view.sort_values("created_at", ascending=False).head(100).iterrows():
        label = f"{row['session_id']}  ·  risk {row['risk_score']:.1f}"
        with st.container(border=True):
            st.markdown(f"**{row['session_id']}**  &nbsp; {severity_badge(row['severity'])} {action_badge(row['action'])}", unsafe_allow_html=True)
            st.caption(f"Agent {row['agent_id']}  ·  {', '.join(row['policy_ids'])}  ·  {row['created_at']}")
            if st.button("Inspect", key=f"inspect-{row['id']}"):
                st.session_state["selected_session"] = row["session_id"]

with right:
    st.markdown("##### Conversation Timeline & Evidence")
    selected = st.session_state.get("selected_session")
    if not selected:
        st.info("Select an incident on the left to inspect its timeline and evidence.")
    else:
        timeline = analytics.conversation_timeline(selected)
        st.markdown(f"**Session:** `{selected}`")
        st.markdown("**Turns**")
        for t in timeline["turns"]:
            speaker_label = "🤖 Agent" if t["speaker"] == "agent" else ("👤 Customer" if t["speaker"] == "customer" else "⚙ System")
            st.markdown(f"<div class='vs-card'><span class='vs-muted'>[{t['turn_index']}] {speaker_label}</span><br/>{t['text']}</div>", unsafe_allow_html=True)

        st.markdown("**Evidence**")
        for v in timeline["violations"]:
            st.markdown(
                f"<div class='vs-card'>{severity_badge(v['severity'])} <b>{v['policy_id']}</b> "
                f"<span class='vs-muted'>({v['layer']}, confidence {v['confidence']:.2f})</span><br/>"
                f"<i>\"{v['statement']}\"</i><br/><span class='vs-muted'>{v['reason']}</span><br/>"
                f"<span class='vs-muted'>{v['source_location']}</span></div>",
                unsafe_allow_html=True,
            )
        if not timeline["violations"]:
            st.caption("No violation evidence recorded for this session.")
