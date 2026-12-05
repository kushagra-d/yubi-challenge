import json
from pathlib import Path

import src.dashboard._bootstrap  # noqa: F401,E402

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.analytics import metrics as analytics
from src.core.config import DATA_DIR
from src.dashboard.theme import PLOTLY_TEMPLATE, inject_css

st.set_page_config(page_title="VoxSentinel - System Health", layout="wide")
inject_css()

st.title("System Health")

summary = analytics.summary()
stats = analytics.ingestion_stats()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Events Ingested", f"{stats['total_events']:,}")
c2.metric("Turns Recorded", f"{stats['total_turns']:,}")
c3.metric("Unprocessed Events", f"{stats['unprocessed_events']:,}")
c4.metric("Decisions Recorded", f"{summary['total_decisions']:,}")

st.divider()
lat = summary["latency_ms"]
l1, l2, l3, l4, l5 = st.columns(5)
l1.metric("Avg Latency (ms)", f"{lat['avg']:.3f}")
l2.metric("P50 (ms)", f"{lat['p50']:.3f}")
l3.metric("P95 (ms)", f"{lat['p95']:.3f}")
l4.metric("P99 (ms)", f"{lat['p99']:.3f}")
l5.metric("Max (ms)", f"{lat['max']:.3f}")

st.divider()
st.markdown("##### Decision Throughput Over Time (per-second buckets)")
series = analytics.throughput_timeseries()
if series:
    df = pd.DataFrame(series)
    fig = go.Figure(go.Scatter(x=df["bucket_start_s"], y=df["count"], mode="lines", line={"shape": "spline"}))
    fig.update_layout(**PLOTLY_TEMPLATE["layout"], height=320, xaxis_title="seconds since first decision", yaxis_title="decisions/sec")
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No decisions recorded yet.")

st.divider()
st.markdown("##### Latest Reproducible Benchmark (Section 6)")
bench_path = DATA_DIR / "benchmark_results.json"
if bench_path.exists():
    bench = json.loads(bench_path.read_text())
    bc1, bc2, bc3 = st.columns(3)
    bc1.metric("Dataset Size", f"{bench['dataset_size']:,} calls")
    bc2.metric("Throughput", f"{bench['throughput_events_per_sec']:.1f} events/sec")
    bc3.metric("P99 Latency (ms)", f"{bench['latency_ms']['p99']:.3f}")
    with st.expander("Full benchmark report (scripts/run_benchmark.py output)"):
        st.json(bench)
else:
    st.info("No benchmark report found yet. Run `make benchmark` to generate data/benchmark_results.json.")
