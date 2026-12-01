"""
Vendor Directory Page.
Clean, scannable directory of onboarded vendors with interactive row selection,
color-coded key-value profile cards, and direct links to application history.
"""

from __future__ import annotations

import html
from typing import List, Tuple

import streamlit as st

from config import VENDOR_CATEGORIES
from modules.data_cache import get_apps_cached, get_vendors_cached
from modules.ui_components import render_page_header, status_badge


def _pick_vendor(vendor_id: str) -> None:
    st.session_state["vd_selected_id"] = vendor_id


def _open_app_review(application_id: str) -> None:
    st.session_state["selected_application_id"] = application_id
    st.session_state["current_page"] = "Applications"


def _render_kv_card(title: str, rows: List[Tuple[str, str]], color_variant: str) -> None:
    rows_html = "".join(
        f'<div class="vf-kv-row">'
        f'<span class="vf-kv-lbl">{html.escape(k)}</span>'
        f'<span class="vf-kv-val">{html.escape(str(val or "—"))}</span>'
        f"</div>"
        for k, val in rows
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
        "Search onboarded vendors, inspect profiles, and trace application history.",
        pending_count=pending_cnt,
    )

    all_vendors = get_vendors_cached()
    approved_cnt = sum(1 for v in all_vendors if v.get("onboarding_status") == "APPROVED")
    cats_count = len({v.get("vendor_category") for v in all_vendors if v.get("vendor_category")})

    # SUMMARY STRIP
    st.markdown(
        f"""
        <div class="vf-confirmed-strip">
            <div>
                <strong style="color:#0F172A; font-size:0.92rem;">🏢 Directory Overview</strong>
                <span style="color:#64748B; font-size:0.82rem; margin-left:0.5rem;">
                    Active Categories: <strong>{cats_count}</strong>
                </span>
            </div>
            <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
                {status_badge(f"Total Vendors: {len(all_vendors)}")}
                {status_badge(f"Approved: {approved_cnt}")}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # SEARCH & FILTERS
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

    vendor_ids = [v["vendor_id"] for v in vendors]
    if st.session_state.get("vd_selected_id") not in vendor_ids:
        st.session_state["vd_selected_id"] = vendor_ids[0]
    selected_vid = st.session_state["vd_selected_id"]

    # INTERACTIVE VENDOR LIST
    with st.container(border=True):
        st.markdown(f"**Onboarded Vendors ({len(vendors)})**")
        for v in vendors:
            vid = v["vendor_id"]
            is_sel = vid == selected_vid
            src_lbl = "Sample" if v.get("is_sample") else "Submitted"
            loc_str = f"{v.get('city') or '-'}, {v.get('state') or '-'}"

            with st.container(border=True):
                col_info, col_tax, col_stat, col_btn = st.columns([2.4, 1.6, 1.1, 1.0])
                with col_info:
                    st.markdown(f"**{v['legal_name']}**")
                    st.caption(f"`{vid}` · {v.get('vendor_category') or 'General'} · {loc_str}")
                with col_tax:
                    st.markdown(f"GSTIN: `{v.get('gstin') or '-'}`")
                    st.caption(f"Added: {str(v.get('created_at'))[:10]} · {src_lbl}")
                with col_stat:
                    st.markdown(f"<div style='padding-top:0.3rem;'>{status_badge(v['onboarding_status'])}</div>", unsafe_allow_html=True)
                with col_btn:
                    btn_lbl = "Viewing ✓" if is_sel else "View →"
                    btn_type = "primary" if is_sel else "secondary"
                    st.button(
                        btn_lbl,
                        key=f"vd_pick_{vid}",
                        type=btn_type,
                        width="stretch",
                        on_click=_pick_vendor,
                        args=(vid,),
                    )

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

    # SELECTED VENDOR PROFILE CARDS
    v_row = next(v for v in vendors if v["vendor_id"] == selected_vid)
    st.markdown(f"#### 🔍 Selected Vendor Profile — **{v_row['legal_name']}**")

    d1, d2, d3 = st.columns(3)
    with d1:
        _render_kv_card(
            "🏢 Company & Contact",
            [
                ("Vendor ID", v_row["vendor_id"]),
                ("Category", v_row.get("vendor_category")),
                ("Location", f"{v_row.get('city') or '-'}, {v_row.get('state') or '-'}"),
                ("Contact", v_row.get("contact_person")),
                ("Email", v_row.get("contact_email")),
            ],
            "blue",
        )
    with d2:
        _render_kv_card(
            "🆔 Tax & Compliance",
            [
                ("Status", v_row.get("onboarding_status")),
                ("GSTIN", v_row.get("gstin")),
                ("PAN", v_row.get("pan")),
                ("Country", v_row.get("country")),
                ("Registered", str(v_row.get("created_at"))[:10]),
            ],
            "indigo",
        )
    with d3:
        _render_kv_card(
            "🏦 Banking Profile (Masked)",
            [
                ("Account Holder", v_row.get("account_holder_name")),
                ("Bank Name", v_row.get("bank_name")),
                ("Account No.", v_row.get("account_number_masked")),
                ("IFSC Code", v_row.get("ifsc_code")),
                ("Source", "Sample" if v_row.get("is_sample") else "Submitted"),
            ],
            "slate",
        )

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    # RELATED APPLICATIONS (Filtered in memory!)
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
            st.markdown(f"**📋 Onboarding Application History ({len(related_apps)})**")
            for ra in related_apps:
                raid = ra["application_id"]
                raw_reason = str(ra.get("decision_reason") or "").strip()
                short_reason = raw_reason.split(".")[0][:75] if raw_reason else "Processed"

                rc1, rc2, rc3 = st.columns([2.8, 1.0, 1.1])
                with rc1:
                    st.markdown(f"**`{raid}`** · {str(ra.get('created_at'))[:10]}")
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
