import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import streamlit as st

from src.analytics import metrics as analytics
from src.dashboard.theme import inject_css
from src.policies.registry import registry
from src.simulation.replay import replay_session

st.set_page_config(page_title="VoxSentinel - Policy Management", layout="wide")
inject_css()

st.title("Policy Management")

tab_defs, tab_versions, tab_drift, tab_replay = st.tabs(
    ["Current Policies", "Version History", "Policy Drift", "Safety Replay"]
)

with tab_defs:
    version, policies = registry.get_policies()
    st.caption(f"Active policy version: `{version}`")
    pol_df = pd.DataFrame([
        {
            "policy_id": p.policy_id, "category": p.category, "severity": p.severity.value,
            "mandatory": p.mandatory, "layer": p.layer, "description": p.description,
        }
        for p in policies
    ])
    st.dataframe(pol_df, use_container_width=True, height=560)

with tab_versions:
    versions = registry.list_versions()
    st.caption(f"{len(versions)} policy version(s) on record. A version is a content hash -- "
               "editing any field of any policy produces a new version id and never rewrites "
               "an existing one (Section 7.9/7.10).")
    st.dataframe(pd.DataFrame(versions), use_container_width=True)

with tab_drift:
    versions = [v["version"] for v in registry.list_versions()]
    if len(versions) < 2:
        st.info("Only one policy version exists -- publish a new version (via the registry API) to compare drift.")
    else:
        c1, c2 = st.columns(2)
        va = c1.selectbox("Version A (baseline)", versions, index=0)
        vb = c2.selectbox("Version B (candidate)", versions, index=len(versions) - 1)
        if st.button("Compare versions"):
            diff = registry.diff_versions(va, vb)
            d1, d2, d3 = st.columns(3)
            d1.metric("Added", len(diff["added"]))
            d2.metric("Removed", len(diff["removed"]))
            d3.metric("Changed", len(diff["changed"]))
            st.json(diff)

with tab_replay:
    st.markdown(
        "Re-run a previously recorded conversation through the current policy version to see "
        "whether it would now be caught differently -- without mutating the original decision "
        "(Section 4.6 / 7.10)."
    )
    decisions = analytics.recent_decisions(limit=200)
    sessions = sorted({d["session_id"] for d in decisions})
    if not sessions:
        st.info("No recorded sessions yet.")
    else:
        session_id = st.selectbox("Session to replay", sessions)
        if st.button("Replay against current policy version", type="primary"):
            result = replay_session(session_id)
            st.json(result)
            if result.get("drift_detected"):
                st.warning("Drift detected: the current policy version would produce a different outcome than the original decision.")
            else:
                st.success("No drift: replay matches the most recent original decision.")
