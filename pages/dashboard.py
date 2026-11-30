"""
Vendor Management Dashboard Page.
Clean executive overview with KPI cards, Plotly charts, searchable applications,
and concise Pending Actions.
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
        "Monitor onboarding applications, pending reviews, and vendor approvals.",
        pending_count=pending_apps,
    )

    # A. KPI CARDS
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Total Applications", total_apps, "All submissions")
    with k2:
        pct = f"{round((approved_apps / total_apps) * 100)}% approval rate" if total_apps else "0%"
        render_kpi_card("Approved Vendors", len(vendors), pct)
    with k3:
        pct_p = f"{round((pending_apps / total_apps) * 100)}% awaiting review" if total_apps else "0%"
        render_kpi_card("Pending Review", pending_apps, pct_p)
    with k4:
        pct_r = f"{round((rejected_apps / total_apps) * 100)}% blocked" if total_apps else "0%"
        render_kpi_card("Rejected", rejected_apps, pct_r)

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # B & C. CHARTS ROW
    chart_left, chart_right = st.columns(2)
    with chart_left:
        with st.container(border=True):
            st.markdown("**Application Status Distribution**")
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
                    hole=0.58,
                    color="Status",
                    color_discrete_map={"Approved": "#059669", "Pending": "#D97706", "Rejected": "#DC2626"},
                )
                fig_donut.update_layout(margin=dict(t=10, b=10, l=10, r=10), height=240, paper_bgcolor="rgba(0,0,0,0)")
                st.plotly_chart(fig_donut, width="stretch")
            else:
                st.info("No applications recorded yet.")

    with chart_right:
        with st.container(border=True):
            st.markdown("**Application Trend**")
            if total_apps > 0:
                df_dates = pd.DataFrame([{"Date": str(a["created_at"])[:10], "Count": 1} for a in apps])
                trend_df = df_dates.groupby("Date", as_index=False)["Count"].sum().sort_values("Date")
                fig_line = px.line(trend_df, x="Date", y="Count", markers=True)
                fig_line.update_traces(line_color="#1E3A8A", line_width=2.5)
                fig_line.update_layout(
                    margin=dict(t=10, b=10, l=10, r=10),
                    height=240,
                    yaxis_dtick=1,
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                )
                st.plotly_chart(fig_line, width="stretch")
            else:
                st.info("No trend data yet.")

    # D & E. RECENT APPLICATIONS + PENDING ACTIONS
    left_tbl, right_pending = st.columns([1.65, 1])

    with left_tbl:
        with st.container(border=True):
            st.markdown("**Recent Applications**")
            f_col1, f_col2 = st.columns([2.2, 1])
            with f_col1:
                search_q = st.text_input("Search", placeholder="Search vendor name, ID, or GSTIN...", key="dash_search", label_visibility="collapsed")
            with f_col2:
                status_f = st.selectbox("Status", ["ALL", "APPROVED", "PENDING", "REJECTED", "DRAFT"], key="dash_status", label_visibility="collapsed")

            filtered_apps = list_applications(status_filter=status_f, search_query=search_q)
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
                            if st.button("Open →", key=f"dash_row_open_{aid}", use_container_width=True):
                                st.session_state["selected_application_id"] = aid
                                st.session_state["current_page"] = "Applications"
                                st.rerun()
            else:
                st.info("No matching applications found.")


    with right_pending:
        with st.container(border=True):
            st.markdown("**Action Needed**")
            pending_list = [a for a in apps if a["status"] in ("PENDING", "DRAFT")]
            if not pending_list:
                st.success("All caught up.")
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
                    c_info, c_btn = st.columns([2.2, 1])
                    with c_info:
                        st.markdown(f"**{p_app['legal_name'] or aid}**")
                        st.caption(f"{' · '.join(tags[:2])}")
                    with c_btn:
                        if st.button("Review", key=f"pend_btn_{aid}", width="stretch"):
                            st.session_state["selected_application_id"] = aid
                            st.session_state["current_page"] = "Applications"
                            st.rerun()
                    st.divider()
