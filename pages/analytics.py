"""
Procurement Analytics Page.
Computes operational metrics and minimal palette-matched Plotly charts
from cached SQLite records keyed by DB revision.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from database import get_db_revision
from modules.data_cache import (
    get_all_logs_cached,
    get_all_validations_cached,
    get_apps_cached,
)
from modules.ui_components import render_kpi_card, render_page_header


@st.cache_data(show_spinner=False)
def _build_analytics_charts(rev: int, include_samples: bool, apps: list, validations: list, dur_items: tuple):
    df_status = pd.DataFrame([{"Status": a["status"]} for a in apps]).value_counts().reset_index(name="Count")
    fig1 = px.bar(
        df_status,
        x="Status",
        y="Count",
        color="Status",
        color_discrete_map={"APPROVED": "#166534", "PENDING": "#D97706", "REJECTED": "#991B1B", "DRAFT": "#64748B"},
    )
    fig1.update_layout(
        height=250,
        margin=dict(t=10, b=10, l=10, r=10),
        yaxis_dtick=1,
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#475569"),
    )
    fig1.update_yaxes(gridcolor="#E2E8F0", zeroline=False)
    fig1.update_xaxes(showgrid=False)

    df_t = pd.DataFrame([{"Date": str(a["created_at"])[:10], "Count": 1} for a in apps])
    df_t = df_t.groupby("Date", as_index=False)["Count"].sum().sort_values("Date")
    fig2 = px.area(df_t, x="Date", y="Count", markers=True)
    fig2.update_traces(line_color="#2563EB", fillcolor="rgba(37, 99, 235, 0.08)", marker=dict(size=7, color="#2563EB"))
    fig2.update_layout(
        height=250,
        margin=dict(t=10, b=10, l=10, r=10),
        yaxis_dtick=1,
        xaxis_title="",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#475569"),
    )
    fig2.update_yaxes(gridcolor="#E2E8F0", zeroline=False)
    fig2.update_xaxes(type="category", showgrid=False)

    fig3 = None
    if dur_items:
        df_dur = pd.DataFrame([{"Application ID": k, "Duration (ms)": v} for k, v in dur_items])
        fig3 = px.histogram(df_dur, x="Duration (ms)", nbins=10, color_discrete_sequence=["#2563EB"])
        fig3.update_layout(
            height=250,
            margin=dict(t=10, b=10, l=10, r=10),
            yaxis_title="Count",
            yaxis_dtick=1,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#475569"),
        )
        fig3.update_yaxes(gridcolor="#E2E8F0", zeroline=False)

    fig4 = None
    issue_rows = [
        {"Validation Check": v["validation_name"].split("—")[-1].strip()}
        for v in validations
        if v["result"] in ("FAIL", "WARNING", "MANUAL_REVIEW")
    ]
    if issue_rows:
        df_iss = pd.DataFrame(issue_rows).value_counts().reset_index(name="Count")
        fig4 = px.bar(df_iss, x="Count", y="Validation Check", orientation="h", color_discrete_sequence=["#D97706"])
        fig4.update_layout(
            height=250,
            margin=dict(t=10, b=10, l=10, r=10),
            xaxis_dtick=1,
            yaxis_title="",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#475569"),
        )
        fig4.update_xaxes(gridcolor="#E2E8F0", zeroline=False)
        fig4.update_yaxes(automargin=True)

    return fig1, fig2, fig3, fig4


def render_analytics() -> None:
    all_apps = get_apps_cached()
    pending_cnt = sum(1 for a in all_apps if a["status"] == "PENDING")

    render_page_header(
        "Procurement Analytics",
        "Operational throughput, verification latency, and onboarding exception insights.",
        pending_count=pending_cnt,
    )

    with st.container(border=True):
        c_chk, c_meta = st.columns([2.5, 1.5])
        with c_chk:
            include_samples = st.checkbox(
                "Include sample data in analytics",
                value=True,
                key="analytics_include_samples",
            )
        apps = all_apps if include_samples else [a for a in all_apps if not a.get("is_sample")]
        sample_count = sum(1 for a in all_apps if a.get("is_sample"))
        live_count = len(all_apps) - sample_count
        with c_meta:
            st.markdown(
                f"<div style='text-align:right; font-size:0.8rem; color:#64748B; padding-top:0.35rem;'>"
                f"Scope: <strong class='vf-mono'>{len(apps)}</strong> runs ({live_count} live · {sample_count} sample)</div>",
                unsafe_allow_html=True,
            )

    if not apps:
        st.info("No applications match the current scope.")
        return

    app_id_set = {a["application_id"] for a in apps}
    validations = [v for v in get_all_validations_cached() if v["application_id"] in app_id_set]
    logs = [l for l in get_all_logs_cached() if l["application_id"] in app_id_set]

    total = len(apps)
    approved = sum(1 for a in apps if a["status"] == "APPROVED")
    pending = sum(1 for a in apps if a["status"] == "PENDING")
    rejected = sum(1 for a in apps if a["status"] == "REJECTED")
    manual_rev = sum(1 for a in apps if a.get("human_review_required"))

    dur_by_app = {}
    for l in logs:
        dur_by_app[l["application_id"]] = dur_by_app.get(l["application_id"], 0.0) + float(l.get("duration_ms", 0.0))
    avg_proc_ms = round(sum(dur_by_app.values()) / len(dur_by_app), 1) if dur_by_app else 0.0

    incomplete_apps = {
        v["application_id"]
        for v in validations
        if v["validation_name"] == "Mandatory Information & Completeness" and v["result"] != "PASS"
    }
    dup_count = sum(
        1 for v in validations if v["validation_name"] == "Duplicate Vendor Detection" and v["result"] != "PASS"
    )

    m1, m2, m3, m4 = st.columns(4)
    with m1:
        render_kpi_card("Total Applications", total, delta=f"{live_count} live / {sample_count} sample", accent="blue")
    with m2:
        render_kpi_card("Approval Rate", f"{round((approved / total) * 100)}%", delta=f"{approved} approved", accent="green")
    with m3:
        render_kpi_card("Pending Rate", f"{round((pending / total) * 100)}%", delta=f"{pending} pending", accent="amber")
    with m4:
        render_kpi_card("Rejection Rate", f"{round((rejected / total) * 100)}%", delta=f"{rejected} rejected", accent="red")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
    m5, m6, m7, m8 = st.columns(4)
    with m5:
        render_kpi_card("Avg Pipeline Latency", f"{avg_proc_ms} ms", delta="12-stage execution", accent="blue")
    with m6:
        render_kpi_card("Manual Review Queue", manual_rev, delta="Flagged checks", accent="amber")
    with m7:
        render_kpi_card("Doc Incompleteness", f"{round((len(incomplete_apps) / total) * 100)}%", delta=f"{len(incomplete_apps)} incomplete", accent="red")
    with m8:
        render_kpi_card("Duplicate Detections", dup_count, delta="Exact / fuzzy match", accent="slate")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    fig1, fig2, fig3, fig4 = _build_analytics_charts(
        get_db_revision(),
        include_samples,
        apps,
        validations,
        tuple(sorted(dur_by_app.items())),
    )

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.markdown("**Onboarding Status Distribution**")
            st.plotly_chart(fig1, width="stretch", config={"displayModeBar": False})

    with c2:
        with st.container(border=True):
            st.markdown("**Applications Over Time**")
            st.plotly_chart(fig2, width="stretch", config={"displayModeBar": False})

    c3, c4 = st.columns(2)
    with c3:
        with st.container(border=True):
            st.markdown("**Processing Duration Distribution (ms)**")
            if fig3 is not None:
                st.plotly_chart(fig3, width="stretch", config={"displayModeBar": False})
            else:
                st.info("No processing duration records yet.")

    with c4:
        with st.container(border=True):
            st.markdown("**Top Exception Drivers**")
            if fig4 is not None:
                st.plotly_chart(fig4, width="stretch", config={"displayModeBar": False})
            else:
                st.success("No pending or rejection issues recorded in this scope.")
