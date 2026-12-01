"""
Vendor Management Dashboard Page.
Executive 4-KPI overview, minimal palette-matched analytics charts,
and Recent Onboarding Runs interactive table.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from database import get_db_revision
from modules.data_cache import (
    get_all_validations_cached,
    get_apps_cached,
)
from modules.ui_components import (
    compute_risk_score,
    render_kpi_card,
    render_page_header,
)


def _go_to_app(application_id: str) -> None:
    st.session_state["selected_application_id"] = application_id
    st.session_state["current_page"] = "Applications"


def _go_to_page(page_key: str) -> None:
    st.session_state["current_page"] = page_key


@st.cache_data(show_spinner=False)
def _build_dashboard_charts(rev: int, approved: int, pending: int, rejected: int, apps_dates: tuple):
    status_df = pd.DataFrame(
        [
            {"Status": "Approved", "Count": approved},
            {"Status": "Pending", "Count": pending},
            {"Status": "Rejected", "Count": rejected},
        ]
    )
    fig_donut = px.pie(
        status_df,
        names="Status",
        values="Count",
        hole=0.64,
        color="Status",
        color_discrete_map={"Approved": "#166534", "Pending": "#D97706", "Rejected": "#991B1B"},
    )
    fig_donut.update_traces(textinfo="value+percent", textposition="inside", textfont=dict(size=12))
    fig_donut.update_layout(
        margin=dict(t=8, b=8, l=8, r=8),
        height=235,
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5, font=dict(color="#475569")),
    )

    df_dates = pd.DataFrame([{"Date": d, "Count": 1} for d in apps_dates])
    trend_df = df_dates.groupby("Date", as_index=False)["Count"].sum().sort_values("Date")
    fig_line = px.area(trend_df, x="Date", y="Count", markers=True)
    fig_line.update_traces(
        line_color="#2563EB",
        line_width=2.5,
        fillcolor="rgba(37, 99, 235, 0.08)",
        marker=dict(size=7, color="#2563EB"),
    )
    fig_line.update_layout(
        margin=dict(t=8, b=8, l=8, r=8),
        height=235,
        yaxis_dtick=1,
        xaxis_title="",
        yaxis_title="Runs",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#475569"),
    )
    fig_line.update_yaxes(gridcolor="#E2E8F0", zeroline=False)
    fig_line.update_xaxes(type="category", showgrid=False)
    return fig_donut, fig_line


def render_dashboard() -> None:
    apps = get_apps_cached()
    validations = get_all_validations_cached()

    total_apps = len(apps)
    approved_apps = sum(1 for a in apps if a["status"] == "APPROVED")
    pending_apps = sum(1 for a in apps if a["status"] == "PENDING")
    rejected_apps = sum(1 for a in apps if a["status"] == "REJECTED")

    render_page_header(
        "Executive Onboarding Dashboard",
        "Monitor automated vendor verifications, risk posture, and pending compliance exceptions.",
        pending_count=pending_apps,
    )

    # 1. 4-COLUMN KPI CARDS
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Total Applications", total_apps, delta=f"{total_apps} onboarding runs", accent="blue")
    with k2:
        rate = round((approved_apps / total_apps) * 100) if total_apps else 0
        render_kpi_card("Auto-Approval Rate", f"{rate}%", delta=f"{approved_apps} approved", accent="green")
    with k3:
        render_kpi_card("Pending Review", pending_apps, delta="Awaiting officer action" if pending_apps else "Queue clear", accent="amber")
    with k4:
        render_kpi_card("Flagged / Rejected", rejected_apps, delta="Blocked compliance risk", accent="red")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # 2. 2-COLUMN MINIMAL ANALYTICS SECTION
    chart_left, chart_right = st.columns(2)
    if total_apps > 0:
        dates_tuple = tuple(str(a["created_at"])[:10] for a in apps)
        fig_donut, fig_line = _build_dashboard_charts(
            get_db_revision(), approved_apps, pending_apps, rejected_apps, dates_tuple
        )
    else:
        fig_donut, fig_line = None, None

    with chart_left:
        with st.container(border=True):
            st.markdown("**Decision Breakdown**")
            if fig_donut is not None:
                st.plotly_chart(fig_donut, width="stretch", config={"displayModeBar": False})
            else:
                st.info("No applications recorded yet.")

    with chart_right:
        with st.container(border=True):
            st.markdown("**Onboarding Volume Trend**")
            if fig_line is not None:
                st.plotly_chart(fig_line, width="stretch", config={"displayModeBar": False})
            else:
                st.info("No trend data yet.")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # 3. RECENT ONBOARDING RUNS TABLE
    with st.container(border=True):
        hdr_l, hdr_r = st.columns([3.2, 1.0])
        with hdr_l:
            st.markdown("**Recent Onboarding Runs**")
            st.caption("Select any row to jump directly to its Master-Detail inspection panel.")
        with hdr_r:
            st.button(
                "+ New",
                type="primary",
                width="stretch",
                key="dash_quick_new",
                on_click=_go_to_page,
                args=("New Application",),
            )

        f1, f2 = st.columns([2.5, 1])
        with f1:
            search_q = st.text_input("Search runs", placeholder="Filter by vendor name, ID, or GSTIN...", key="dash_search", label_visibility="collapsed")
        with f2:
            status_f = st.selectbox("Filter status", ["ALL", "APPROVED", "PENDING", "REJECTED", "DRAFT"], key="dash_status", label_visibility="collapsed")

        val_by_app = {}
        for v in validations:
            val_by_app.setdefault(v["application_id"], []).append(v)

        q_lower = search_q.strip().lower()
        filtered = [
            a for a in apps
            if (status_f == "ALL" or a["status"] == status_f)
            and (
                not q_lower
                or q_lower in (a.get("legal_name") or "").lower()
                or q_lower in (a.get("gstin") or "").lower()
                or q_lower in (a.get("application_id") or "").lower()
            )
        ]

        if not filtered:
            st.info("No onboarding runs match the current filter.")
            return

        status_icon = {
            "APPROVED": "🟢 APPROVED",
            "PENDING": "🟡 PENDING",
            "REJECTED": "🔴 REJECTED",
            "DRAFT": "⚪ DRAFT",
        }
        rows = []
        for a in filtered[:12]:
            aid = a["application_id"]
            r_score = compute_risk_score(val_by_app.get(aid, []), a["status"])
            rows.append(
                {
                    "Run ID": aid,
                    "Vendor Name": a.get("legal_name") or "(Unnamed)",
                    "GSTIN": a.get("gstin") or "—",
                    "Method": a.get("submission_method") or "Structured Form",
                    "Risk Score": r_score,
                    "Status": status_icon.get(a["status"], a["status"]),
                    "Submitted": str(a.get("created_at") or "")[:10],
                }
            )

        df_runs = pd.DataFrame(rows)
        event = st.dataframe(
            df_runs,
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="dash_runs_table",
            column_config={
                "Run ID": st.column_config.TextColumn("Run ID", width="small"),
                "Vendor Name": st.column_config.TextColumn("Vendor Name", width="medium"),
                "GSTIN": st.column_config.TextColumn("Tax ID / GSTIN", width="small"),
                "Risk Score": st.column_config.ProgressColumn(
                    "Risk Score",
                    min_value=0,
                    max_value=100,
                    format="%d / 100",
                    width="small",
                ),
                "Status": st.column_config.TextColumn("Decision", width="small"),
                "Submitted": st.column_config.TextColumn("Date", width="small"),
            },
        )

        sel_rows = event.selection.rows if hasattr(event, "selection") else []
        if sel_rows:
            picked_id = rows[sel_rows[0]]["Run ID"]
            st.button(
                f"Inspect {picked_id} in Applications →",
                type="primary",
                key="dash_inspect_sel_btn",
                on_click=_go_to_app,
                args=(picked_id,),
            )
