import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import streamlit as st

from src.analytics import metrics as analytics
from src.dashboard.theme import inject_css, simulated_data_banner

st.set_page_config(page_title="VoxSentinel - Live Monitoring", layout="wide")
inject_css()

st.title("Live Monitoring")
simulated_data_banner()
st.caption(
    "This view is pull-based (press Refresh), not a push/websocket stream -- an honest "
    "limitation of a single-command local demo. See docs/architecture.md for how a real "
    "deployment would wire this to an event bus instead."
)

if st.button("Refresh now", type="primary"):
    st.rerun()

decisions = analytics.recent_decisions(limit=200)

if not decisions:
    st.info("No calls ingested yet. Run `make seed` or POST to /events.")
else:
    df = pd.DataFrame(decisions)
    df["decided_at"] = pd.to_datetime(df["decided_at"])
    df = df.sort_values("decided_at", ascending=False)

    f1, f2, f3 = st.columns(3)
    agents = ["all"] + sorted(df["agent_id"].unique().tolist())
    severities = ["all"] + sorted(df["severity"].unique().tolist())
    actions = ["all"] + sorted(df["action"].unique().tolist())
    agent_filter = f1.selectbox("Agent", agents)
    severity_filter = f2.selectbox("Severity", severities)
    action_filter = f3.selectbox("Action", actions)

    view = df
    if agent_filter != "all":
        view = view[view["agent_id"] == agent_filter]
    if severity_filter != "all":
        view = view[view["severity"] == severity_filter]
    if action_filter != "all":
        view = view[view["action"] == action_filter]

    st.dataframe(
        view[["decided_at", "session_id", "agent_id", "agent_type", "risk_score", "severity", "action", "processing_ms"]],
        use_container_width=True,
        height=560,
        column_config={
            "risk_score": st.column_config.ProgressColumn("Risk Score", min_value=0, max_value=100, format="%.1f"),
            "processing_ms": st.column_config.NumberColumn("Latency (ms)", format="%.3f"),
            "decided_at": st.column_config.DatetimeColumn("Decided At"),
        },
    )
    st.caption(f"Showing {len(view)} of {len(df)} most recent decisions.")
