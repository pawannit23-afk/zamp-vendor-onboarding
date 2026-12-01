"""
Vendor Directory Page.
Clean enterprise directory of onboarded vendors with interactive dataframe/card selection,
monospace identifiers, semantic status dot pills, and direct review links.
"""

from __future__ import annotations

import html
from typing import List, Tuple

import pandas as pd
import streamlit as st

from config import VENDOR_CATEGORIES
from modules.data_cache import get_apps_cached, get_vendors_cached
from modules.ui_components import render_kpi_card, render_page_header, status_badge


def _pick_vendor(vendor_id: str) -> None:
    st.session_state["vd_selected_id"] = vendor_id


def _open_app_review(application_id: str) -> None:
    st.session_state["selected_application_id"] = application_id
    st.session_state["current_page"] = "Applications"


def _render_kv_card(title: str, rows: List[Tuple[str, str]], color_variant: str, mono_keys: set = None) -> None:
    mono_keys = mono_keys or set()
    rows_html = ""
    for k, val in rows:
        cls = "vf-kv-val vf-mono" if k in mono_keys else "vf-kv-val"
        rows_html += (
            f'<div class="vf-kv-row">'
            f'<span class="vf-kv-lbl">{html.escape(k)}</span>'
            f'<span class="{cls}">{html.escape(str(val or "—"))}</span>'
            f"</div>"
        )
    st.markdown(
        f"""
        <div class="vf-profile-card vf-profile-card-{color_variant}">
            <div class="vf-profile-title">{html.escape(title)}</div>
            {rows_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_vendor_database() -> None:
    all_apps = get_apps_cached()
    pending_cnt = sum(1 for a in all_apps if a["status"] == "PENDING")

    render_page_header(
        "Vendor Directory",
        "Search approved vendor master records, inspect compliance profiles, and trace application history.",
        pending_count=pending_cnt,
    )

    all_vendors = get_vendors_cached()
    approved_cnt = sum(1 for v in all_vendors if v.get("onboarding_status") == "APPROVED")
    cats_count = len({v.get("vendor_category") for v in all_vendors if v.get("vendor_category")})

    # Top Summary KPIs
    k1, k2, k3 = st.columns(3)
    with k1:
        render_kpi_card("Registered Vendors", len(all_vendors), delta="Active directory", accent="blue")
    with k2:
        render_kpi_card("Approved & Verified", approved_cnt, delta="Compliance cleared", accent="green")
    with k3:
        render_kpi_card("Vendor Categories", cats_count, delta="Active segments", accent="slate")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # Search & Filter Card
    with st.container(border=True):
        c1, c2, c3 = st.columns([2.2, 1, 1.2])
        with c1:
            q = st.text_input(
                "Search",
                placeholder="Search by company name, GSTIN, or Vendor ID...",
                key="vd_search",
                label_visibility="collapsed",
            )
        with c2:
            st_filter = st.selectbox(
                "Status",
                ["ALL", "APPROVED", "PENDING", "REJECTED"],
                key="vd_status",
                label_visibility="collapsed",
            )
        with c3:
            cat_filter = st.selectbox(
                "Category",
                ["ALL"] + VENDOR_CATEGORIES,
                key="vd_cat",
                label_visibility="collapsed",
            )

    q_lower = q.strip().lower()
    vendors = [
        v for v in all_vendors
        if (st_filter == "ALL" or v.get("onboarding_status") == st_filter)
        and (cat_filter == "ALL" or v.get("vendor_category") == cat_filter)
        and (
            not q_lower
            or q_lower in (v.get("legal_name") or "").lower()
            or q_lower in (v.get("gstin") or "").lower()
            or q_lower in (v.get("vendor_id") or "").lower()
        )
    ]

    if not vendors:
        st.info("No vendors found matching your search criteria.")
        return

    # Interactive Vendor Master Table (single-row click selection)
    with st.container(border=True):
        st.markdown(f"**Vendor Master Records ({len(vendors)})** — Click a row to inspect details")
        v_rows = [
            {
                "Vendor ID": v["vendor_id"],
                "Legal Name": v.get("legal_name") or "—",
                "Category": v.get("vendor_category") or "General",
                "Location": f"{v.get('city') or '-'}, {v.get('state') or '-'}",
                "GSTIN": v.get("gstin") or "—",
                "Status": f"🟢 {v['onboarding_status']}" if v["onboarding_status"] == "APPROVED" else v["onboarding_status"],
                "Onboarded": str(v.get("created_at") or "")[:10],
            }
            for v in vendors
        ]
        df_ev = st.dataframe(
            pd.DataFrame(v_rows),
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="vd_master_table",
            column_config={
                "Vendor ID": st.column_config.TextColumn("Vendor ID", width="small"),
                "Legal Name": st.column_config.TextColumn("Legal Name", width="medium"),
                "GSTIN": st.column_config.TextColumn("Tax ID / GSTIN", width="small"),
                "Status": st.column_config.TextColumn("Status", width="small"),
                "Onboarded": st.column_config.TextColumn("Added", width="small"),
            },
        )

    vendor_ids = [v["vendor_id"] for v in vendors]
    sel_indices = df_ev.selection.rows if hasattr(df_ev, "selection") else []
    if sel_indices:
        selected_vid = v_rows[sel_indices[0]]["Vendor ID"]
        st.session_state["vd_selected_id"] = selected_vid
    else:
        if st.session_state.get("vd_selected_id") not in vendor_ids:
            st.session_state["vd_selected_id"] = vendor_ids[0]
        selected_vid = st.session_state["vd_selected_id"]

    v_row = next(v for v in vendors if v["vendor_id"] == selected_vid)
    st.markdown(
        f"##### Selected Profile — **{v_row['legal_name']}** "
        f"<span class='vf-mono' style='font-size:0.82rem; color:#64748B;'>({selected_vid})</span>",
        unsafe_allow_html=True,
    )

    d1, d2, d3 = st.columns(3)
    with d1:
        _render_kv_card(
            "Company & Contact",
            [
                ("Vendor ID", v_row["vendor_id"]),
                ("Category", v_row.get("vendor_category")),
                ("Location", f"{v_row.get('city') or '-'}, {v_row.get('state') or '-'}"),
                ("Contact", v_row.get("contact_person")),
                ("Email", v_row.get("contact_email")),
            ],
            "blue",
            mono_keys={"Vendor ID"},
        )
    with d2:
        _render_kv_card(
            "Tax & Compliance",
            [
                ("Status", v_row.get("onboarding_status")),
                ("GSTIN", v_row.get("gstin")),
                ("PAN", v_row.get("pan")),
                ("Country", v_row.get("country")),
                ("Registered", str(v_row.get("created_at"))[:10]),
            ],
            "indigo",
            mono_keys={"GSTIN", "PAN", "Registered"},
        )
    with d3:
        _render_kv_card(
            "Banking Profile (Masked)",
            [
                ("Account Holder", v_row.get("account_holder_name")),
                ("Bank Name", v_row.get("bank_name")),
                ("Account No.", v_row.get("account_number_masked")),
                ("IFSC Code", v_row.get("ifsc_code")),
                ("Source", "Sample" if v_row.get("is_sample") else "Submitted"),
            ],
            "slate",
            mono_keys={"Account No.", "IFSC Code"},
        )

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    match_key = (v_row.get("gstin") or v_row.get("legal_name") or "").strip().lower()
    related_apps = [
        ra for ra in all_apps
        if match_key and (
            match_key in (ra.get("gstin") or "").lower()
            or match_key in (ra.get("legal_name") or "").lower()
        )
    ]
    if related_apps:
        with st.container(border=True):
            st.markdown(f"**Onboarding Application History ({len(related_apps)})**")
            for ra in related_apps:
                raid = ra["application_id"]
                raw_reason = str(ra.get("decision_reason") or "").strip()
                short_reason = raw_reason.split(".")[0][:75] if raw_reason else "Processed"

                rc1, rc2, rc3 = st.columns([2.8, 1.0, 1.1])
                with rc1:
                    st.markdown(
                        f"<span class='vf-mono' style='font-weight:600;'>{raid}</span> · "
                        f"<span class='vf-mono' style='font-size:0.78rem; color:#64748B;'>{str(ra.get('created_at'))[:10]}</span>",
                        unsafe_allow_html=True,
                    )
                    st.caption(short_reason)
                with rc2:
                    st.markdown(f"<div style='padding-top:0.25rem;'>{status_badge(ra['status'])}</div>", unsafe_allow_html=True)
                with rc3:
                    st.button(
                        "Open Review →",
                        key=f"vd_open_app_{raid}",
                        width="stretch",
                        on_click=_open_app_review,
                        args=(raid,),
                    )
                st.divider()
