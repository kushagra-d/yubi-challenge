import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.analytics import metrics as analytics
from src.core.db import init_db
from src.dashboard.theme import inject_css, layout_kwargs, simulated_data_banner
from src.policies.registry import registry

st.set_page_config(page_title="VoxSentinel", page_icon="\U0001F6E1", layout="wide")
inject_css()
init_db()
registry.ensure_seeded()

st.title("VoxSentinel")
st.caption("AI Voice Agent Safety & Invariant Verification Platform")
simulated_data_banner()
st.divider()

summary = analytics.summary()

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Calls Audited", f"{summary['total_calls_processed']:,}")
col2.metric("Safety Pass Rate", f"{summary['safety_pass_rate_pct']:.1f}%")
col3.metric("Active Incidents", f"{summary['violations_detected']:,}")
col4.metric("Critical Violations", f"{summary['critical_incidents']:,}")
col5.metric("Escalations", f"{summary['escalation_count']:,}")

st.markdown("##### Processing Latency")
lat = summary["latency_ms"]
lcol1, lcol2, lcol3, lcol4 = st.columns(4)
lcol1.metric("Avg (ms)", f"{lat['avg']:.2f}")
lcol2.metric("P50 (ms)", f"{lat['p50']:.2f}")
lcol3.metric("P95 (ms)", f"{lat['p95']:.2f}")
lcol4.metric("P99 (ms)", f"{lat['p99']:.2f}")

st.divider()

c1, c2 = st.columns(2)

with c1:
    st.markdown("##### Action Distribution")
    action_df = pd.DataFrame(
        [{"action": k, "count": v} for k, v in summary["action_distribution"].items()]
    )
    if not action_df.empty:
        fig = go.Figure(go.Bar(x=action_df["action"], y=action_df["count"]))
        fig.update_layout(**layout_kwargs(height=320))
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No decisions yet. Run `make seed` or ingest events via the API.")

with c2:
    st.markdown("##### Top Violated Policies")
    pol_df = pd.DataFrame(
        [{"policy_id": k, "count": v} for k, v in list(summary["policy_violation_distribution"].items())[:10]]
    )
    if not pol_df.empty:
        fig = go.Figure(go.Bar(x=pol_df["count"], y=pol_df["policy_id"], orientation="h"))
        fig.update_layout(**layout_kwargs(height=320, yaxis={"autorange": "reversed"}))
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No violations recorded yet.")

st.divider()
st.markdown("##### Severity Distribution")
sev_df = pd.DataFrame(
    [{"severity": k, "count": v} for k, v in summary["severity_distribution"].items()]
)
if not sev_df.empty:
    order = ["none", "low", "medium", "high", "critical"]
    sev_df["order"] = sev_df["severity"].apply(lambda s: order.index(s) if s in order else 99)
    sev_df = sev_df.sort_values("order")
    fig = go.Figure(go.Bar(x=sev_df["severity"], y=sev_df["count"]))
    fig.update_layout(**layout_kwargs(height=280))
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No decisions yet.")

st.caption(f"Current policy version: `{registry.latest_version()}`  ·  Use the sidebar to navigate between dashboard pages.")
