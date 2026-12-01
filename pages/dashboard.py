"""
Vendor Management Dashboard Page.
Executive 4-KPI overview, minimal palette-matched analytics charts,
Recent Onboarding Runs interactive table, and Admin Vendor Self-Service Invite Link generator.
"""

from __future__ import annotations

import html
import pandas as pd
import plotly.express as px
import streamlit as st

import database
from database import get_db_revision
from modules.data_cache import (
    get_all_validations_cached,
    get_apps_cached,
)
from modules.ui_components import (
    compute_risk_score,
    render_kpi_card,
    render_page_header,
    status_badge,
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
        margin=dict(t=12, b=36, l=12, r=12),
        height=235,
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="top", y=-0.04, xanchor="center", x=0.5, font=dict(color="#475569")),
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


def _render_admin_invite_card() -> None:
    """Admin-only Vendor Self-Service invite link generator and invitation status log."""
    with st.container(border=True):
        st.html(
            """
            <div class="vf-invite-box" style="background:#EFF6FF; border:1px solid #BFDBFE; border-radius:10px;
                 padding:0.85rem 1rem; margin-bottom:0.85rem;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                    <div>
                        <strong style="font-size:0.96rem; color:#0F172A;">🔗 Vendor Self-Service Invite Link</strong>
                        <span style="font-size:0.8rem; color:#475569; margin-left:0.45rem;">
                            Generate a single-use onboarding link so an external vendor can submit documents directly.
                        </span>
                    </div>
                    <span style="background:#FFFFFF; color:#1D4ED8; border:1px solid #BFDBFE; border-radius:999px;
                          padding:0.15rem 0.6rem; font-size:0.72rem; font-weight:600;">Admin Only</span>
                </div>
            </div>
            """
        )

        create_fn = getattr(database, "create_vendor_invitation", None)
        list_fn = getattr(database, "list_vendor_invitations", None)
        if not callable(create_fn) or not callable(list_fn):
            st.info("Vendor invitation backend functions are pending integration in database.py.")
            return

        c_name, c_email, c_btn = st.columns([1.4, 1.4, 1.2])
        with c_name:
            inv_name = st.text_input(
                "Vendor Name (Optional)",
                placeholder="e.g. Acme Logistics Pvt Ltd",
                key="dash_inv_vendor_name",
            )
        with c_email:
            inv_email = st.text_input(
                "Vendor Email (Optional)",
                placeholder="e.g. onboarding@acmelogistics.in",
                key="dash_inv_vendor_email",
            )
        with c_btn:
            st.html("<div style='height:1.72rem;'></div>")
            if st.button(
                "Create Invite Link",
                type="primary",
                width="stretch",
                key="dash_generate_invite_btn",
            ):
                created = create_fn(
                    vendor_name=inv_name.strip(),
                    vendor_email=inv_email.strip(),
                    created_by="Admin",
                )
                st.session_state["last_generated_invite"] = created

        last_inv = st.session_state.get("last_generated_invite")
        if isinstance(last_inv, dict) and last_inv.get("token"):
            tok = last_inv["token"]
            rel_link = f"?mode=vendor&token={tok}"
            full_local_url = f"http://localhost:8501/{rel_link}"
            st.success(f"Invitation token generated: `{tok}`")
            l1, l2 = st.columns(2)
            with l1:
                st.caption("Query-string invite path (append to your app URL):")
                st.code(rel_link, language=None)
            with l2:
                st.caption("Local shareable URL (open in an incognito / vendor tab):")
                st.code(full_local_url, language=None)

        invites = list_fn()
        if invites:
            st.markdown("**Recent Vendor Invitations**")
            delete_fn = getattr(database, "delete_vendor_invitation", None)
            deactivate_fn = getattr(database, "deactivate_vendor_invitation", None)
            for inv in invites[:8]:
                tok = str(inv.get("token") or "")
                v_name = str(inv.get("vendor_name") or "").strip() or "General Vendor Invite"
                v_email = str(inv.get("vendor_email") or "").strip()
                inv_status = str(inv.get("status") or "ACTIVE").upper()
                app_id = str(inv.get("application_id") or "").strip()
                created_at = str(inv.get("created_at") or "")[:16]

                email_html = (
                    f" · <span style='color:#475569;'>{html.escape(v_email)}</span>"
                    if v_email
                    else ""
                )
                app_html = (
                    f" · App ID: <span class='vf-mono' style='color:#2563EB; font-weight:600;'>{html.escape(app_id)}</span>"
                    if app_id
                    else ""
                )
                with st.container(border=True):
                    c_info, c_meta, c_deact, c_del = st.columns(
                        [3.0, 1.35, 0.9, 0.7],
                        vertical_alignment="center",
                    )
                    with c_info:
                        st.html(
                            f"<div style='font-size:0.82rem; color:#0F172A;'>"
                            f"<span class='vf-mono' style='font-weight:600; color:#1D4ED8;'>{html.escape(tok)}</span>"
                            f"&nbsp;—&nbsp;<strong>{html.escape(v_name)}</strong>{email_html}{app_html}"
                            f"</div>"
                        )
                    with c_meta:
                        st.html(
                            f"<div style='display:flex; align-items:center; justify-content:flex-end; gap:0.6rem; flex-wrap:wrap;'>"
                            f"<span class='vf-mono' style='font-size:0.74rem; color:#64748B;'>{html.escape(created_at)}</span>"
                            f"{status_badge(inv_status)}"
                            f"</div>"
                        )
                    with c_deact:
                        if inv_status == "ACTIVE" and callable(deactivate_fn):
                            if st.button(
                                "Deactivate",
                                key=f"deact_inv_{tok}",
                                width="stretch",
                            ):
                                deactivate_fn(tok)
                                last_gen = st.session_state.get("last_generated_invite")
                                if isinstance(last_gen, dict) and last_gen.get("token") == tok:
                                    st.session_state.pop("last_generated_invite", None)
                                st.toast(f"Deactivated invitation {tok}")
                                st.rerun()
                    with c_del:
                        if callable(delete_fn) and st.button(
                            "Delete",
                            key=f"del_inv_{tok}",
                            width="stretch",
                        ):
                            delete_fn(tok)
                            last_gen = st.session_state.get("last_generated_invite")
                            if isinstance(last_gen, dict) and last_gen.get("token") == tok:
                                st.session_state.pop("last_generated_invite", None)
                            st.toast(f"Deleted invitation {tok}")
                            st.rerun()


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
        hdr_l, hdr_r = st.columns([4, 1])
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
        else:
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
                    "Run ID": st.column_config.TextColumn("Run ID", width="medium"),
                    "Vendor Name": st.column_config.TextColumn("Vendor Name", width="medium"),
                    "GSTIN": st.column_config.TextColumn("Tax ID / GSTIN", width="medium"),
                    "Method": st.column_config.TextColumn("Method", width="medium"),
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

    # 4. ADMIN-ONLY VENDOR SELF-SERVICE INVITE LINK GENERATOR
    if st.session_state.get("user_role") == "Admin":
        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
        _render_admin_invite_card()
