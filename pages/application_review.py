"""
Applications Master-Detail Review Page.
Features an interactive Streamlit dataframe with column_config (ProgressColumn Risk Scores,
formatted dates, status indicators, and single-row selection) above a 4-tab Master-Detail
inspection panel: Validation Breakdown, Uploaded Documents, Communication Draft, Audit Timeline.
"""

from __future__ import annotations

import html
import json
import os
import re
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st

from database import (
    append_decision_history,
    promote_application_to_vendor,
    upsert_application,
)
from modules.data_cache import (
    get_all_validations_cached,
    get_application_bundle_cached,
    get_apps_cached,
)
from modules.document_classifier import classify_and_build_checklist
from modules.storage_manager import StorageError, get_file
from modules.ui_components import (
    compute_risk_score,
    render_decision_banner,
    render_evidence_table,
    render_page_header,
    render_risk_meter,
    render_timeline_stage,
    status_badge,
)
from modules.workflow_processor import process_vendor_application


def _crisp_label(v: Dict[str, str]) -> str:
    """Converts verbose validation explanations into crisp 2-5 word labels."""
    name = v.get("validation_name", "")
    res = v.get("result", "")
    exp = v.get("explanation", "")

    if res == "PASS":
        pass_map = {
            "Mandatory Information & Completeness": "All docs & fields present",
            "Document Validation — Readability & Classification": "Readable & classified",
            "Document Validation — Expiry Check": "All documents valid",
            "Tax Validation — GSTIN Format": "GSTIN format valid",
            "Tax Validation — PAN Format": "PAN format valid",
            "Tax Validation — PAN & GSTIN Consistency": "PAN matches GSTIN",
            "Tax Validation — GST State Consistency": "State matches GSTIN",
            "Banking Validation — IFSC Format": "IFSC format valid",
            "Banking Validation — Account Name Match": "Account name matches",
            "Duplicate Vendor Detection": "No duplicates found",
            "Cross-Source Consistency Check": "Docs match form",
            "Authenticity Check — GSTN Portal Registry": "GSTIN ACTIVE (Sandbox)",
            "Authenticity Check — Income Tax PAN Registry": "PAN ACTIVE (Sandbox)",
            "Authenticity Check — Bank Penny-Drop (IMPS)": "Bank ACTIVE (Sandbox)",
        }
        return pass_map.get(name, "Check passed")

    if "Mandatory Information" in name:
        m_doc = re.search(r"Missing required documents?:\s*([^.;]+)", exp, re.IGNORECASE)
        if m_doc:
            return f"Missing: {m_doc.group(1).strip()}"
        m_fld = re.search(r"Missing mandatory fields?:\s*([^.;]+)", exp, re.IGNORECASE)
        if m_fld:
            return f"Missing: {m_fld.group(1).strip()}"
        return "Missing required info"

    if "Readability" in name:
        return "Unreadable / wrong file"
    if "Expiry" in name:
        return "Expired document"
    if "GSTIN Format" in name:
        return "Invalid GSTIN format"
    if "PAN Format" in name:
        return "Invalid PAN format"
    if "PAN & GSTIN Consistency" in name:
        return "PAN-GSTIN mismatch"
    if "GST State Consistency" in name:
        return "State-GSTIN mismatch"
    if "IFSC Format" in name:
        return "Invalid IFSC format"
    if "Account Name Match" in name:
        return "Account name mismatch"
    if "Duplicate" in name:
        return "Duplicate GSTIN/PAN" if res == "FAIL" else "Possible duplicate"
    if "Cross-Source" in name:
        return "Form vs doc conflict"
    if "GSTN Portal" in name:
        return "GSTIN CANCELLED" if res == "FAIL" else "GSTN check needed"
    if "PAN Registry" in name:
        return "Invalid PAN" if res == "FAIL" else "PAN check needed"
    if "Bank Penny-Drop" in name:
        return "Invalid IFSC / Bank" if res == "FAIL" else "Bank check needed"

    return exp[:36] + ("..." if len(exp) > 36 else "")


def _render_kv_card(title: str, rows: List[Tuple[str, str]], color_variant: str) -> None:
    rows_html = "".join(
        f'<div class="vf-kv-row">'
        f'<span class="vf-kv-lbl">{html.escape(k)}</span>'
        f'<span class="vf-kv-val">{html.escape(str(val or "—"))}</span>'
        f"</div>"
        for k, val in rows
    )
    st.html(
        f"""
        <div class="vf-profile-card vf-profile-card-{color_variant}">
            <div class="vf-profile-title">{html.escape(title)}</div>
            {rows_html}
        </div>
        """
    )


def _render_step_scorecard(step_num: int, title: str, subtitle: str, items: list) -> None:
    if not items:
        st.html(
            f"""
            <div class="vf-step-card vf-step-card-{step_num}">
                <div class="vf-step-card-hdr">
                    <div>
                        <p class="vf-step-card-title">{html.escape(title)}</p>
                        <p class="vf-step-card-sub">{html.escape(subtitle)}</p>
                    </div>
                    {status_badge("PENDING")}
                </div>
                <p style="font-size:0.8rem; color:#64748B;">No checks recorded yet.</p>
            </div>
            """
        )
        return

    has_fail = any(i["result"] == "FAIL" for i in items)
    has_warn = any(i["result"] in ("WARNING", "MANUAL_REVIEW") for i in items)
    overall = "FAIL" if has_fail else ("MANUAL_REVIEW" if has_warn else "PASS")

    ordered = [i for i in items if i["result"] != "PASS"] + [i for i in items if i["result"] == "PASS"]
    rows_html = ""
    for item in ordered:
        short_name = item["validation_name"].split("—")[-1].strip()
        short_name = short_name.replace("Mandatory Information & Completeness", "Required Docs & Fields")
        crisp = _crisp_label(item)
        badge = status_badge(item["result"])
        rows_html += (
            f'<div class="vf-check-row">'
            f'  <div>'
            f'    <div class="vf-check-name">{html.escape(short_name)}</div>'
            f'    <div class="vf-check-note">{html.escape(crisp)}</div>'
            f'  </div>'
            f'  <div>{badge}</div>'
            f'</div>'
        )

    st.html(
        f"""
        <div class="vf-step-card vf-step-card-{step_num}">
            <div class="vf-step-card-hdr">
                <div>
                    <p class="vf-step-card-title">{html.escape(title)}</p>
                    <p class="vf-step-card-sub">{html.escape(subtitle)}</p>
                </div>
                {status_badge(overall)}
            </div>
            {rows_html}
        </div>
        """
    )


def render_application_review() -> None:
    apps = get_apps_cached()
    all_vals = get_all_validations_cached()
    pending_cnt = sum(1 for a in apps if a["status"] == "PENDING")

    render_page_header(
        "Applications & Verification Review",
        "Click any onboarding application row below to open its Master-Detail audit workspace.",
        pending_count=pending_cnt,
    )

    if not apps:
        st.info("No vendor applications found. Submit a new application to begin.")
        return

    # 1. INTERACTIVE APPLICATIONS MASTER TABLE (with single-row click selection)
    val_by_app: Dict[str, list] = {}
    for v in all_vals:
        val_by_app.setdefault(v["application_id"], []).append(v)

    status_lbl_map = {
        "APPROVED": "🟢 APPROVED",
        "PENDING": "🟡 PENDING",
        "REJECTED": "🔴 REJECTED",
        "DRAFT": "⚪ DRAFT",
    }

    with st.container(border=True):
        top_c1, top_c2 = st.columns([2.5, 1.5])
        with top_c1:
            st.markdown("**All Vendor Applications** (Click a row to inspect)")
        with top_c2:
            approved_cnt = sum(1 for a in apps if a["status"] == "APPROVED")
            rejected_cnt = sum(1 for a in apps if a["status"] == "REJECTED")
            st.markdown(
                f"<div style='text-align:right;'>"
                f"{status_badge(f'Approved: {approved_cnt}')} &nbsp;"
                f"{status_badge(f'Pending: {pending_cnt}')} &nbsp;"
                f"{status_badge(f'Rejected: {rejected_cnt}')}"
                f"</div>",
                unsafe_allow_html=True,
            )

        table_rows = []
        for a in apps:
            aid = a["application_id"]
            r_score = compute_risk_score(val_by_app.get(aid, []), a["status"])
            table_rows.append(
                {
                    "Application ID": aid,
                    "Vendor Name": a.get("legal_name") or "(Unnamed)",
                    "Category": a.get("vendor_category") or "General",
                    "GSTIN": a.get("gstin") or "—",
                    "Risk Score": r_score,
                    "Status": status_lbl_map.get(a["status"], a["status"]),
                    "Submitted": str(a.get("created_at") or "")[:10],
                }
            )

        df_apps = pd.DataFrame(table_rows)
        df_event = st.dataframe(
            df_apps,
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key="apps_master_table",
            column_config={
                "Application ID": st.column_config.TextColumn("Application ID", width="small"),
                "Vendor Name": st.column_config.TextColumn("Vendor Name", width="medium"),
                "Category": st.column_config.TextColumn("Category", width="small"),
                "GSTIN": st.column_config.TextColumn("Tax ID / GSTIN", width="small"),
                "Risk Score": st.column_config.ProgressColumn(
                    "Risk Score",
                    min_value=0,
                    max_value=100,
                    format="%d / 100",
                    width="small",
                ),
                "Status": st.column_config.TextColumn("Status", width="small"),
                "Submitted": st.column_config.TextColumn("Submitted", width="small"),
            },
        )

    app_ids = [a["application_id"] for a in apps]
    sel_indices = df_event.selection.rows if hasattr(df_event, "selection") else []
    if sel_indices:
        selected_id = table_rows[sel_indices[0]]["Application ID"]
        st.session_state["selected_application_id"] = selected_id
    else:
        default_id = st.session_state.get("selected_application_id")
        selected_id = default_id if default_id in app_ids else app_ids[0]
        st.session_state["selected_application_id"] = selected_id

    app_row, docs, validations, logs, history = get_application_bundle_cached(selected_id)
    if not app_row:
        st.error("Application record could not be loaded.")
        return

    risk_score = compute_risk_score(validations, app_row["status"])

    # 2. MASTER-DETAIL HEADER STRIP
    with st.container(border=True):
        hdr_l, hdr_r = st.columns([3.4, 1.0])
        with hdr_l:
            st.html(
                f"<h4 style='margin:0;'>Master-Detail Inspection — <strong>{html.escape(app_row['legal_name'] or '(Unnamed)')}</strong> "
                f"<span class='vf-mono' style='font-size:0.84rem; color:#64748B;'>({selected_id})</span></h4>"
            )
        with hdr_r:
            rerun_clicked = st.button("⚡ Re-Run", type="primary", width="stretch", key="rerun_pipeline_btn")

        st.html(
            f"""
            <div class="vf-app-meta-strip">
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Application ID</span>
                    <span class="vf-meta-val vf-mono">{html.escape(app_row['application_id'])}</span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Submitted Date</span>
                    <span class="vf-meta-val vf-mono">{html.escape(str(app_row['created_at'])[:10])}</span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Risk Score</span>
                    <span class="vf-meta-val vf-mono">{risk_score} / 100</span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Assigned Queue</span>
                    <span class="vf-meta-val">{html.escape(app_row.get('assigned_reviewer', 'Procurement Queue'))}</span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Status</span>
                    <span>{status_badge(app_row['status'])}</span>
                </div>
            </div>
            """
        )

    if rerun_clicked:
        timeline_placeholder = st.empty()
        streamed_logs = []

        def on_stage(log_item):
            streamed_logs.append(log_item)
            with timeline_placeholder.container():
                st.markdown("##### Live Execution Progress")
                for item in streamed_logs:
                    render_timeline_stage(item)

        process_vendor_application(
            dict(app_row),
            existing_docs=docs,
            run_ai_extraction=app_row.get("submission_method") == "Document & AI-Assisted Extraction",
            stage_callback=on_stage,
        )
        st.rerun()

    # 3. MASTER-DETAIL 4 TABBED VIEWS (concise labels prevent tab overflow arrows)
    tab_val, tab_docs, tab_comm, tab_audit = st.tabs(
        [
            "⚖️ Validation",
            "📄 Documents",
            "✉️ Communication",
            "⚡ Audit Timeline",
        ]
    )

    # ---------------- TAB 1: VALIDATION BREAKDOWN ----------------
    with tab_val:
        dec_l, dec_r = st.columns([2, 1])
        with dec_l:
            render_decision_banner(app_row["status"], app_row.get("decision_reason", ""), selected_id)
        with dec_r:
            render_risk_meter(risk_score)

        st.markdown("##### 3-Step Verification Scorecard")
        if validations:
            step1_checks = [
                v for v in validations
                if "Document Validation" in v["validation_name"] or "Mandatory Information" in v["validation_name"]
            ]
            step3_checks = [
                v for v in validations
                if v["validation_name"].startswith("Authenticity Check")
            ]
            step2_checks = [
                v for v in validations
                if v not in step1_checks and v not in step3_checks
            ]

            sc1, sc2, sc3 = st.columns(3)
            with sc1:
                _render_step_scorecard(1, "Step 1 · Document Validation", "Upload, readability & expiry", step1_checks)
            with sc2:
                _render_step_scorecard(2, "Step 2 · Data Verification", "GST/PAN math, bank & duplicates", step2_checks)
            with sc3:
                _render_step_scorecard(3, "Step 3 · Document Authenticity", "GSTN, PAN & Penny-Drop (Sandbox)", step3_checks)
        else:
            st.info("No validation results recorded yet.")

        st.markdown("<div style='height:0.75rem;'></div>", unsafe_allow_html=True)
        st.markdown("##### Side-by-Side Evidence Comparison")
        render_evidence_table(app_row, docs, validations)

        st.markdown("<div style='height:0.75rem;'></div>", unsafe_allow_html=True)

        # Conditional Reviewer Actions (Hidden for finalized applications)
        is_finalized = app_row["status"] in ("APPROVED", "REJECTED")
        has_unresolved_checks = any(v["result"] in ("FAIL", "MANUAL_REVIEW") for v in validations)

        if is_finalized:
            with st.container(border=True):
                fin_c1, fin_c2 = st.columns([3, 1.2])
                with fin_c1:
                    st.markdown(f"**Final Decision Recorded:** {status_badge(app_row['status'])}", unsafe_allow_html=True)
                    st.caption("This application is finalized. Reviewer decision buttons are hidden.")
                with fin_c2:
                    if st.button("Re-open as Pending", key=f"reopen_app_btn_{selected_id}", width="stretch"):
                        upd = dict(app_row)
                        upd["status"] = "PENDING"
                        upd["decision_reason"] = "Re-opened by administrator for re-evaluation."
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], "PENDING", "Admin Re-open", "Procurement Officer", upd["decision_reason"])
                        st.rerun()
        else:
            with st.container(border=True):
                st.markdown("**Authorized Reviewer Actions**")
                rev_note = st.text_input(
                    "Reviewer Note / Reason (Required for Approval Override or Rejection)",
                    placeholder="Enter reason for decision...",
                    key=f"rev_action_note_{selected_id}",
                )
                override_confirm = st.checkbox(
                    "Authorize policy override (required only if approving with unresolved checks)",
                    key=f"rev_override_chk_{selected_id}",
                )

                act1, act2, act3, act4, act5 = st.columns([1.0, 1.15, 0.95, 1.1, 0.85])
                with act1:
                    if st.button("Reviewed", width="stretch", key=f"act_reviewed_{selected_id}"):
                        upd = dict(app_row)
                        upd["assigned_reviewer"] = "Procurement Officer (Reviewed)"
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], app_row["status"], "Reviewer Action", "Procurement Officer", rev_note or "Marked as reviewed.")
                        st.success("Marked as reviewed.")
                        st.rerun()
                with act2:
                    if st.button("Request Info", width="stretch", key=f"act_req_info_{selected_id}"):
                        upd = dict(app_row)
                        upd["status"] = "PENDING"
                        upd["decision_reason"] = rev_note or "Additional information requested."
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], "PENDING", "Reviewer Action", "Procurement Officer", upd["decision_reason"])
                        st.rerun()
                with act3:
                    if st.button("Escalate", width="stretch", key=f"act_escalate_{selected_id}"):
                        upd = dict(app_row)
                        upd["status"] = "PENDING"
                        upd["assigned_reviewer"] = "Compliance Escalation Team"
                        upd["decision_reason"] = rev_note or "Escalated for compliance verification."
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], "PENDING", "Escalation", "Procurement Officer", upd["decision_reason"])
                        st.rerun()
                with act4:
                    if st.button("Approve", type="primary", width="stretch", key=f"act_approve_{selected_id}"):
                        if has_unresolved_checks and (not override_confirm or not rev_note.strip()):
                            st.error("Check Authorization Override and enter a reason to approve with unresolved checks.")
                        else:
                            upd = dict(app_row)
                            upd["status"] = "APPROVED"
                            upd["human_review_required"] = 0
                            upd["decision_reason"] = rev_note.strip() or "Approved by procurement reviewer."
                            upsert_application(upd)
                            promote_application_to_vendor(selected_id)
                            append_decision_history(
                                selected_id,
                                app_row["status"],
                                "APPROVED",
                                "Manual Approval",
                                "Procurement Officer",
                                upd["decision_reason"],
                                override_flag=has_unresolved_checks,
                            )
                            st.success("Approved and added to Vendor Directory.")
                            st.rerun()
                with act5:
                    if st.button("Reject", width="stretch", key=f"act_reject_{selected_id}"):
                        if not rev_note.strip():
                            st.error("Please enter a rejection reason.")
                        else:
                            upd = dict(app_row)
                            upd["status"] = "REJECTED"
                            upd["decision_reason"] = rev_note.strip()
                            upsert_application(upd)
                            append_decision_history(selected_id, app_row["status"], "REJECTED", "Manual Rejection", "Procurement Officer", rev_note.strip())
                            st.rerun()

        if app_row["status"] in ("APPROVED", "PENDING", "FLAGGED", "REJECTED"):
            st.markdown("<div style='margin-top:0.5rem'></div>", unsafe_allow_html=True)
            if st.button("Reopen for Vendor Correction", width="stretch", key=f"act_reopen_{selected_id}"):
                from database import create_vendor_invitation
                inv = create_vendor_invitation(
                    vendor_name=app_row.get("legal_name", "") or "Vendor",
                    vendor_email=app_row.get("contact_email", "") or "",
                    created_by="Procurement Officer",
                )
                note_txt = rev_note.strip() or "Please review and correct the flagged fields/documents."
                upd = dict(app_row)
                upd["status"] = "PENDING"
                upd["decision_reason"] = f"Reopened for vendor correction: {note_txt}"
                upsert_application(upd)
                append_decision_history(
                    selected_id,
                    app_row["status"],
                    "PENDING",
                    "Reopened for Correction",
                    "Procurement Officer",
                    note_txt,
                )
                from pages.dashboard import _detect_app_base_url
                base_url = _detect_app_base_url().rstrip("/")
                st.session_state[f"reopen_link_{selected_id}"] = f"{base_url}/?mode=vendor&token={inv['token']}&reopen={selected_id}"
                st.session_state[f"reopen_note_{selected_id}"] = note_txt
                st.rerun()

        reopen_url = st.session_state.get(f"reopen_link_{selected_id}")
        if reopen_url:
            reopen_note = st.session_state.get(f"reopen_note_{selected_id}", "")
            st.success("Application reopened! Share this link with the vendor to submit corrections:")
            st.code(reopen_url, language=None)
            v_email = app_row.get("contact_email") or ""
            subj = f"Action Required: Correct & Resubmit Vendor Application ({selected_id})"
            body = (
                f"Dear {app_row.get('legal_name') or 'Vendor'},\n\n"
                f"Your onboarding application ({selected_id}) has been reopened for correction.\n"
                f"Reviewer Note: {reopen_note}\n\n"
                f"Please update and resubmit your details using this link:\n{reopen_url}\n\n"
                f"Thank you,\nProcurement Team"
            )
            from urllib.parse import quote
            mailto_href = f"mailto:{quote(v_email)}?subject={quote(subj)}&body={quote(body)}"
            st.link_button("Open Correction Email in Email App", mailto_href, width="stretch")

    # ---------------- TAB 2: UPLOADED DOCUMENTS & PROFILE ----------------
    with tab_docs:
        p1, p2, p3 = st.columns(3)
        with p1:
            _render_kv_card(
                "Company Details",
                [
                    ("Legal Name", app_row["legal_name"]),
                    ("Trade Name", app_row["trade_name"]),
                    ("Type", app_row["business_type"]),
                    ("Category", app_row["vendor_category"]),
                    ("Location", f"{app_row['city'] or '-'}, {app_row['state'] or '-'}"),
                ],
                "blue",
            )
        with p2:
            _render_kv_card(
                "Contact & Tax",
                [
                    ("Contact", app_row["contact_person"]),
                    ("Email", app_row["contact_email"]),
                    ("Phone", app_row["contact_phone"]),
                    ("GSTIN", app_row["gstin"]),
                    ("PAN", app_row["pan"]),
                ],
                "indigo",
            )
        with p3:
            _render_kv_card(
                "Banking Details",
                [
                    ("Account Holder", app_row["account_holder_name"]),
                    ("Bank Name", app_row["bank_name"]),
                    ("Account No.", app_row["account_number_masked"]),
                    ("IFSC Code", app_row["ifsc_code"]),
                    ("Account Type", app_row["account_type"]),
                ],
                "slate",
            )

        st.markdown("<div style='height:0.75rem;'></div>", unsafe_allow_html=True)

        with st.container(border=True):
            st.markdown("##### Document Checklist (Click Uploaded File to Preview)")
            checklist_info = classify_and_build_checklist(
                docs,
                country=app_row.get("country", "India"),
                vendor_category=app_row.get("vendor_category", ""),
            )

            preview_key = f"preview_doc_{selected_id}"
            docs_by_name = {d["file_name"]: d for d in docs}

            for idx, c in enumerate(checklist_info["checklist"]):
                with st.container(border=True):
                    c_doc, c_req, c_stat, c_file = st.columns([2.1, 1.0, 1.1, 2.0])
                    with c_doc:
                        st.markdown(f"**{c['document_name']}**")
                    with c_req:
                        st.caption(c["requirement"])
                    with c_stat:
                        st.markdown(status_badge(c["upload_status"]), unsafe_allow_html=True)
                        ext_st = c.get("extraction_status") or ""
                        if c["upload_status"] == "Uploaded" and ext_st and ext_st != "-":
                            st.caption(f"Extraction: `{ext_st}`")
                    with c_file:
                        fname = c.get("file_name", "-")
                        if c["upload_status"] == "Uploaded" and fname and fname != "-":
                            is_active = st.session_state.get(preview_key) == fname
                            btn_lbl = f"Close {fname}" if is_active else f"📄 {fname}"
                            if st.button(btn_lbl, key=f"open_doc_{selected_id}_{idx}", width="stretch"):
                                if is_active:
                                    st.session_state.pop(preview_key, None)
                                else:
                                    st.session_state[preview_key] = fname
                                st.rerun()
                        else:
                            st.caption("No file attached")

            active_fname = st.session_state.get(preview_key)
            if active_fname and active_fname in docs_by_name:
                d_obj = docs_by_name[active_fname]
                st.divider()
                p_hdr, p_dl = st.columns([3, 1.2])
                ext_status = str(d_obj.get("extraction_status") or d_obj.get("processing_status") or "Pending")
                try:
                    ext_meta = json.loads(d_obj.get("extraction_metadata_json") or "{}")
                    if not isinstance(ext_meta, dict):
                        ext_meta = {}
                except Exception:
                    ext_meta = {}

                with p_hdr:
                    st.markdown(
                        f"**Viewing:** `{d_obj['file_name']}` ({d_obj['file_type']} · {d_obj['classified_type']}) &nbsp;"
                        f"{status_badge(ext_status)}",
                        unsafe_allow_html=True,
                    )
                    meta_parts = []
                    if ext_meta.get("total_pages"):
                        meta_parts.append(
                            f"Pages: {ext_meta.get('processed_pages', 0)}/{ext_meta.get('total_pages', 0)}"
                        )
                    if "native_text_len" in ext_meta or "ocr_text_len" in ext_meta:
                        meta_parts.append(
                            f"Native: {ext_meta.get('native_text_len', 0)} chars · OCR: {ext_meta.get('ocr_text_len', 0)} chars"
                        )
                    if ext_meta.get("ocr_engine"):
                        meta_parts.append(f"Engine: {ext_meta['ocr_engine']}")
                    if d_obj.get("storage_provider"):
                        meta_parts.append(f"Storage: {d_obj['storage_provider']}")
                    if d_obj.get("checksum_sha256"):
                        meta_parts.append(f"SHA256: {str(d_obj['checksum_sha256'])[:12]}…")
                    if meta_parts:
                        st.caption(" · ".join(meta_parts))

                file_bytes_data = None
                storage_retrieve_err = ""
                try:
                    file_bytes_data = get_file(
                        storage_key=str(d_obj.get("storage_key") or ""),
                        storage_provider=str(d_obj.get("storage_provider") or "") or None,
                        fallback_blob=d_obj.get("file_blob"),
                        fallback_path=d_obj.get("storage_path") or None,
                        expected_checksum=str(d_obj.get("checksum_sha256") or "") or None,
                    )
                except StorageError as exc:
                    storage_retrieve_err = str(exc)

                with p_dl:
                    if file_bytes_data is not None:
                        st.download_button(
                            "⬇ Download File",
                            data=file_bytes_data,
                            file_name=d_obj["file_name"],
                            key=f"dl_doc_{selected_id}_{active_fname}",
                            width="stretch",
                        )
                if storage_retrieve_err:
                    st.error(f"Could not retrieve document from private storage: {storage_retrieve_err}")
                if ext_meta.get("extraction_errors"):
                    st.warning("Extraction diagnostics: " + "; ".join(str(e) for e in ext_meta["extraction_errors"]))
                if d_obj.get("file_type") in ("PNG", "JPG", "JPEG") and file_bytes_data is not None:
                    st.image(file_bytes_data, width=480)
                elif d_obj.get("extracted_text"):
                    st.code(d_obj["extracted_text"][:2000], language="text")
                else:
                    st.warning("No selectable text found in this document.")

    # ---------------- TAB 3: COMMUNICATION DRAFT ----------------
    with tab_comm:
        with st.container(border=True):
            st.markdown('<div class="vf-followup-anchor"></div>', unsafe_allow_html=True)
            st.markdown(f"#### Automated Vendor Communication — `{selected_id}`")
            st.caption(
                f"Contextual message drafted for **{app_row['legal_name'] or selected_id}** "
                f"({app_row['contact_email'] or 'No email provided'})."
            )
            f_subj = st.text_input(
                "Email Subject",
                value=app_row.get("followup_subject", ""),
                key=f"followup_subj_edit_{selected_id}",
            )
            f_msg = st.text_area(
                "Email Body",
                value=app_row.get("followup_message", ""),
                height=190,
                key=f"followup_msg_edit_{selected_id}",
            )
            fc1, fc2 = st.columns(2)
            with fc1:
                if st.button("Mark Ready to Send", type="primary", width="stretch", key=f"mark_ready_btn_{selected_id}"):
                    upd = dict(app_row)
                    upd["followup_subject"] = f_subj
                    upd["followup_message"] = f_msg
                    upd["followup_ready"] = 1
                    upsert_application(upd)
                    st.success("Marked as ready for sending.")
            with fc2:
                st.download_button(
                    "⬇ Download Message (.txt)",
                    data=f"Subject: {f_subj}\n\n{f_msg}",
                    file_name=f"{selected_id}_followup.txt",
                    mime="text/plain",
                    key=f"dl_msg_{selected_id}",
                    width="stretch",
                )

    # ---------------- TAB 4: AUDIT TIMELINE ----------------
    with tab_audit:
        st.markdown(f"##### Execution Pipeline Log — `{selected_id}`")
        if logs:
            for log_item in logs:
                render_timeline_stage(log_item)
        else:
            st.info("No processing logs recorded yet. Click 'Re-Run Pipeline' above to execute.")

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        with st.expander("AI Extraction Review & Manual Field Corrections", expanded=False):
            try:
                ai_data = json.loads(app_row.get("ai_extraction_json") or "{}")
            except Exception:
                ai_data = {}

            if ai_data.get("status") == "FAILED":
                st.warning(ai_data.get("error") or "Automatic reading encountered an issue.")
            elif ai_data.get("status") == "SUCCESS":
                fields = ai_data.get("fields", {})
                rows = [
                    {
                        "Field": k,
                        "Extracted Value": v.get("value") or "-",
                        "Source Document": v.get("source_document") or "-",
                        "Confidence": v.get("confidence") or "-",
                    }
                    for k, v in fields.items()
                    if v.get("value") is not None or v.get("requires_human_confirmation")
                ]
                if rows:
                    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
            else:
                st.info("Submitted via Structured Registration Form.")

            st.markdown("**Correct Application Fields & Re-Validate**")
            ec1, ec2, ec3 = st.columns(3)
            with ec1:
                corr_name = st.text_input("Legal Name", value=app_row["legal_name"], key=f"corr_name_{selected_id}")
            with ec2:
                corr_gstin = st.text_input("GSTIN", value=app_row["gstin"], key=f"corr_gstin_{selected_id}").upper()
            with ec3:
                corr_holder = st.text_input("Bank Account Holder", value=app_row["account_holder_name"], key=f"corr_holder_{selected_id}")

            if st.button("Save Corrections & Re-Run Checks", key=f"save_corr_btn_{selected_id}"):
                updated = dict(app_row)
                updated["legal_name"] = corr_name
                updated["gstin"] = corr_gstin
                updated["account_holder_name"] = corr_holder
                append_decision_history(
                    selected_id,
                    app_row["status"],
                    app_row["status"],
                    "Authorized Reviewer Correction",
                    "Procurement Reviewer",
                    "Updated vendor fields during manual review.",
                )
                process_vendor_application(updated, existing_docs=docs, run_ai_extraction=False)
                st.success("Corrections saved.")
                st.rerun()

        if history:
            with st.expander("Decision Audit History", expanded=True):
                st.dataframe(pd.DataFrame(history), width="stretch", hide_index=True)
