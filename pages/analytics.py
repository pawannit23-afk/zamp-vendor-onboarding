"""
Procurement Analytics Page (Section 8).
Computes all metrics and Plotly visualizations strictly from SQLite records,
clearly distinguishing sample records from live submitted applications.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from database import (
    get_all_documents,
    get_all_processing_logs,
    get_all_validation_results,
    list_applications,
)
from modules.ui_components import render_kpi_card, render_page_header


def render_analytics() -> None:
    all_apps = list_applications(include_samples=True)
    pending_cnt = sum(1 for a in all_apps if a["status"] == "PENDING")

    render_page_header(
        "Procurement Analytics",
        "Operational metrics, processing durations, and onboarding bottleneck insights from database records.",
        pending_count=pending_cnt,
    )

    include_samples = st.checkbox(
        "Include pre-loaded sample data in analytics (uncheck to view only live submitted applications)",
        value=True,
        key="analytics_include_samples",
    )

    apps = list_applications(include_samples=include_samples)
    sample_count = sum(1 for a in all_apps if a.get("is_sample"))
    live_count = len(all_apps) - sample_count
    st.caption(f"Database scope: **{len(apps)}** applications shown ({live_count} live submitted · {sample_count} sample records).")

    if not apps:
        st.info("No applications match the current scope.")
        return

    app_id_set = {a["application_id"] for a in apps}
    validations = [v for v in get_all_validation_results() if v["application_id"] in app_id_set]
    logs = [l for l in get_all_processing_logs() if l["application_id"] in app_id_set]
    docs = [d for d in get_all_documents() if d["application_id"] in app_id_set]

    total = len(apps)
    approved = sum(1 for a in apps if a["status"] == "APPROVED")
    pending = sum(1 for a in apps if a["status"] == "PENDING")
    rejected = sum(1 for a in apps if a["status"] == "REJECTED")
    manual_rev = sum(1 for a in apps if a.get("human_review_required"))

    # Processing time per application (sum of stage durations)
    dur_by_app = {}
    for l in logs:
        dur_by_app[l["application_id"]] = dur_by_app.get(l["application_id"], 0.0) + float(l.get("duration_ms", 0.0))
    avg_proc_ms = round(sum(dur_by_app.values()) / len(dur_by_app), 1) if dur_by_app else 0.0

    # Document incompleteness & Duplicate counts
    incomplete_apps = {
        v["application_id"]
        for v in validations
        if v["validation_name"] == "Mandatory Information & Completeness" and v["result"] != "PASS"
    }
    dup_count = sum(
        1 for v in validations if v["validation_name"] == "Duplicate Vendor Detection" and v["result"] != "PASS"
    )

    # 8 Core Metrics (2 rows of 4)
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        render_kpi_card("Total Applications", total, f"{live_count} live / {sample_count} sample")
    with m2:
        render_kpi_card("Approval Rate", f"{round((approved / total) * 100)}%", f"{approved} approved")
    with m3:
        render_kpi_card("Pending Rate", f"{round((pending / total) * 100)}%", f"{pending} pending")
    with m4:
        render_kpi_card("Rejection Rate", f"{round((rejected / total) * 100)}%", f"{rejected} rejected")

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
    m5, m6, m7, m8 = st.columns(4)
    with m5:
        render_kpi_card("Avg Processing Time", f"{avg_proc_ms} ms", "Across 11 pipeline stages")
    with m6:
        render_kpi_card("Manual Review Needed", manual_rev, "Flagged for human check")
    with m7:
        render_kpi_card("Doc Incompleteness", f"{round((len(incomplete_apps) / total) * 100)}%", f"{len(incomplete_apps)} incomplete")
    with m8:
        render_kpi_card("Duplicate Detections", dup_count, "Exact or possible matches")

    st.divider()

    # Charts
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("#### Onboarding Status Distribution")
        df_status = pd.DataFrame([{"Status": a["status"]} for a in apps]).value_counts().reset_index(name="Count")
        fig1 = px.bar(
            df_status,
            x="Status",
            y="Count",
            color="Status",
            color_discrete_map={"APPROVED": "#16A34A", "PENDING": "#D97706", "REJECTED": "#DC2626", "DRAFT": "#64748B"},
        )
        fig1.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10), showlegend=False)
        st.plotly_chart(fig1, width="stretch")

    with c2:
        st.markdown("#### Applications Over Time")
        df_t = pd.DataFrame([{"Date": str(a["created_at"])[:10], "Count": 1} for a in apps])
        df_t = df_t.groupby("Date", as_index=False)["Count"].sum().sort_values("Date")
        fig2 = px.line(df_t, x="Date", y="Count", markers=True)
        fig2.update_traces(line_color="#1D4ED8")
        fig2.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10), yaxis_dtick=1)
        st.plotly_chart(fig2, width="stretch")

    c3, c4 = st.columns(2)
    with c3:
        st.markdown("#### Processing Time Distribution (ms)")
        if dur_by_app:
            df_dur = pd.DataFrame([{"Application ID": k, "Duration (ms)": v} for k, v in dur_by_app.items()])
            fig3 = px.histogram(df_dur, x="Duration (ms)", nbins=10, color_discrete_sequence=["#1D4ED8"])
            fig3.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10))
            st.plotly_chart(fig3, width="stretch")
        else:
            st.info("No processing duration records yet.")

    with c4:
        st.markdown("#### Common Pending / Rejection Reasons")
        issue_rows = [
            {"Validation Check": v["validation_name"]}
            for v in validations
            if v["result"] in ("FAIL", "WARNING", "MANUAL_REVIEW")
        ]
        if issue_rows:
            df_iss = pd.DataFrame(issue_rows).value_counts().reset_index(name="Count")
            fig4 = px.bar(df_iss, x="Count", y="Validation Check", orientation="h", color_discrete_sequence=["#D97706"])
            fig4.update_layout(height=280, margin=dict(t=10, b=10, l=10, r=10))
            st.plotly_chart(fig4, width="stretch")
        else:
            st.success("No pending or rejection issues recorded in this scope.")
