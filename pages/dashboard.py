"""
Vendor Management Dashboard Page.
Clean executive overview with multi-accent KPI cards, clean Plotly charts,
in-memory filtered application cards, and concise Action Needed queue.
"""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from database import get_all_validation_results, list_applications, list_vendors
from modules.ui_components import render_kpi_card, render_page_header, status_badge

SHORT_ISSUE_LABELS = {
    "Mandatory Information & Completeness": "Missing Info / Docs",
    "Tax Validation — GSTIN Format": "GSTIN Format",
    "Tax Validation — PAN Format": "PAN Format",
    "Tax Validation — PAN & GSTIN Consistency": "PAN-GSTIN Mismatch",
    "Tax Validation — GST State Consistency": "State Mismatch",
    "Banking Validation — IFSC Format": "IFSC Format",
    "Banking Validation — Account Name Match": "Bank Name Mismatch",
    "Duplicate Vendor Detection": "Possible Duplicate",
    "Document Validation — Readability & Classification": "Unreadable Document",
    "Document Validation — Expiry Check": "Expired Document",
    "Cross-Source Consistency Check": "Document Conflict",
    "Authenticity Check — GSTN Portal Registry": "GSTN Registry Check",
    "Authenticity Check — Income Tax PAN Registry": "PAN Registry Check",
    "Authenticity Check — Bank Penny-Drop (IMPS)": "Bank Penny-Drop",
}


def render_dashboard() -> None:
    apps = list_applications()
    vendors = list_vendors()
    validations = get_all_validation_results()

    total_apps = len(apps)
    approved_apps = sum(1 for a in apps if a["status"] == "APPROVED")
    pending_apps = sum(1 for a in apps if a["status"] == "PENDING")
    rejected_apps = sum(1 for a in apps if a["status"] == "REJECTED")

    render_page_header(
        "Vendor Management Dashboard",
        "Monitor onboarding applications, automated checks, and vendor approvals in real time.",
        pending_count=pending_apps,
    )

    # A. MULTI-ACCENT KPI CARDS
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Total Applications", total_apps, "All vendor submissions", accent="blue")
    with k2:
        pct = f"{round((approved_apps / total_apps) * 100)}% approval rate" if total_apps else "0%"
        render_kpi_card("Approved Vendors", len(vendors), pct, accent="green")
    with k3:
        pct_p = f"{round((pending_apps / total_apps) * 100)}% awaiting review" if total_apps else "0%"
        render_kpi_card("Pending Review", pending_apps, pct_p, accent="amber")
    with k4:
        pct_r = f"{round((rejected_apps / total_apps) * 100)}% blocked" if total_apps else "0%"
        render_kpi_card("Rejected", rejected_apps, pct_r, accent="red")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # B & C. CHARTS ROW
    chart_left, chart_right = st.columns(2)
    with chart_left:
        with st.container(border=True):
            st.markdown("**📊 Application Status Distribution**")
            if total_apps > 0:
                status_df = pd.DataFrame(
                    [
                        {"Status": "Approved", "Count": approved_apps},
                        {"Status": "Pending", "Count": pending_apps},
                        {"Status": "Rejected", "Count": rejected_apps},
                    ]
                )
                fig_donut = px.pie(
                    status_df,
                    names="Status",
                    values="Count",
                    hole=0.62,
                    color="Status",
                    color_discrete_map={"Approved": "#059669", "Pending": "#D97706", "Rejected": "#DC2626"},
                )
                fig_donut.update_traces(textinfo="value+percent", textposition="inside")
                fig_donut.update_layout(
                    margin=dict(t=8, b=8, l=8, r=8),
                    height=230,
                    paper_bgcolor="rgba(0,0,0,0)",
                    legend=dict(orientation="h", yanchor="bottom", y=-0.12, xanchor="center", x=0.5),
                )
                st.plotly_chart(fig_donut, width="stretch", config={"displayModeBar": False})
            else:
                st.info("No applications recorded yet.")

    with chart_right:
        with st.container(border=True):
            st.markdown("**📈 Onboarding Activity Trend**")
            if total_apps > 0:
                df_dates = pd.DataFrame([{"Date": str(a["created_at"])[:10], "Count": 1} for a in apps])
                trend_df = df_dates.groupby("Date", as_index=False)["Count"].sum().sort_values("Date")
                fig_line = px.area(trend_df, x="Date", y="Count", markers=True)
                fig_line.update_traces(
                    line_color="#2563EB",
                    line_width=2.5,
                    fillcolor="rgba(37, 99, 235, 0.10)",
                    marker=dict(size=7, color="#1D4ED8"),
                )
                fig_line.update_layout(
                    margin=dict(t=8, b=8, l=8, r=8),
                    height=230,
                    yaxis_dtick=1,
                    xaxis_title="",
                    yaxis_title="Applications",
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                )
                fig_line.update_yaxes(gridcolor="#F1F5F9")
                fig_line.update_xaxes(showgrid=False)
                st.plotly_chart(fig_line, width="stretch", config={"displayModeBar": False})
            else:
                st.info("No trend data yet.")

    # D & E. RECENT APPLICATIONS + PENDING ACTIONS
    left_tbl, right_pending = st.columns([1.65, 1])

    with left_tbl:
        with st.container(border=True):
            hdr_c1, hdr_c2 = st.columns([2.4, 1.2])
            with hdr_c1:
                st.markdown("**📋 Recent Applications**")
            with hdr_c2:
                if st.button("+ New Application", type="primary", width="stretch", key="dash_quick_new"):
                    st.session_state["current_page"] = "New Application"
                    st.rerun()

            f_col1, f_col2 = st.columns([2.2, 1])
            with f_col1:
                search_q = st.text_input("Search", placeholder="Search vendor name, ID, or GSTIN...", key="dash_search", label_visibility="collapsed")
            with f_col2:
                status_f = st.selectbox("Status", ["ALL", "APPROVED", "PENDING", "REJECTED", "DRAFT"], key="dash_status", label_visibility="collapsed")

            # Filter in memory instead of opening a second SQLite connection
            q_lower = search_q.strip().lower()
            filtered_apps = [
                a for a in apps
                if (status_f == "ALL" or a["status"] == status_f)
                and (
                    not q_lower
                    or q_lower in (a.get("legal_name") or "").lower()
                    or q_lower in (a.get("gstin") or "").lower()
                    or q_lower in (a.get("application_id") or "").lower()
                )
            ]

            if filtered_apps:
                st.markdown("<div style='height:0.25rem;'></div>", unsafe_allow_html=True)
                for app_item in filtered_apps[:8]:
                    aid = app_item["application_id"]
                    vname = app_item["legal_name"] or "(Unnamed Vendor)"
                    vcat = app_item["vendor_category"] or "General"
                    sub_date = str(app_item["created_at"])[:10]

                    with st.container(border=True):
                        r_info, r_stat, r_btn = st.columns([2.8, 1.1, 0.95])
                        with r_info:
                            st.markdown(f"**{vname}**")
                            st.caption(f"`{aid}` · {vcat} · {sub_date}")
                        with r_stat:
                            st.markdown(f"<div style='padding-top:0.35rem;'>{status_badge(app_item['status'])}</div>", unsafe_allow_html=True)
                        with r_btn:
                            if st.button("Open →", key=f"dash_row_open_{aid}", width="stretch"):
                                st.session_state["selected_application_id"] = aid
                                st.session_state["current_page"] = "Applications"
                                st.rerun()
            else:
                st.info("No matching applications found.")

    with right_pending:
        with st.container(border=True):
            st.markdown("**⚡ Action Needed**")
            pending_list = [a for a in apps if a["status"] in ("PENDING", "DRAFT")]
            if not pending_list:
                st.success("All caught up — zero pending reviews.")
            else:
                issues_by_app = {}
                for v in validations:
                    if v["result"] in ("FAIL", "WARNING", "MANUAL_REVIEW"):
                        short_lbl = SHORT_ISSUE_LABELS.get(v["validation_name"], v["validation_name"])
                        issues_by_app.setdefault(v["application_id"], [])
                        if short_lbl not in issues_by_app[v["application_id"]]:
                            issues_by_app[v["application_id"]].append(short_lbl)

                for p_app in pending_list[:5]:
                    aid = p_app["application_id"]
                    tags = issues_by_app.get(aid, ["Review needed"])
                    with st.container(border=True):
                        c_info, c_btn = st.columns([2.2, 1])
                        with c_info:
                            st.markdown(f"**{p_app['legal_name'] or aid}**")
                            st.caption(f"{' · '.join(tags[:2])}")
                        with c_btn:
                            if st.button("Review", key=f"pend_btn_{aid}", width="stretch"):
                                st.session_state["selected_application_id"] = aid
                                st.session_state["current_page"] = "Applications"
                                st.rerun()
