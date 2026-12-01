"""
Application Processing & Review Page.
Clean, structured 3-tab review experience:
  1. Verification & Decision (Decision Banner + 3-Step Scorecard + Actions + Blue Follow-Up Box)
  2. Profile & Documents (3 Color-Coded Profile Cards + Interactive Document Checklist)
  3. 12-Stage Pipeline & Audit (Timeline + AI Extraction Review + Decision Audit History)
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
    get_application,
    get_application_documents,
    get_decision_history,
    get_processing_logs,
    get_validation_results,
    list_applications,
    promote_application_to_vendor,
    upsert_application,
)
from modules.document_classifier import classify_and_build_checklist
from modules.ui_components import (
    render_decision_banner,
    render_page_header,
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
    """Renders a color-accented key-value card for Vendor Profile."""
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


def _render_step_scorecard(step_num: int, title: str, subtitle: str, items: list) -> None:
    """Renders a clean side-by-side verification step card with crisp 2-5 word labels."""
    if not items:
        st.markdown(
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
            """,
            unsafe_allow_html=True,
        )
        return

    has_fail = any(i["result"] == "FAIL" for i in items)
    has_warn = any(i["result"] in ("WARNING", "MANUAL_REVIEW") for i in items)
    overall = "FAIL" if has_fail else ("MANUAL_REVIEW" if has_warn else "PASS")

    # Sort issues first, then passed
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

    st.markdown(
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
        """,
        unsafe_allow_html=True,
    )


def _render_followup_box(app_row: Dict, selected_id: str) -> None:
    """Renders the highlighted sky-blue Follow-Up Communication card scoped to selected_id."""
    with st.container(border=True):
        st.markdown('<div class="vf-followup-anchor"></div>', unsafe_allow_html=True)
        st.markdown(f"#### ✉️ Follow-Up Communication — `{selected_id}`")
        st.caption(
            f"Pre-drafted email for **{app_row['legal_name'] or selected_id}** "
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
            height=150,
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
                "Download Message (.txt)",
                data=f"Subject: {f_subj}\n\n{f_msg}",
                file_name=f"{selected_id}_followup.txt",
                mime="text/plain",
                key=f"dl_msg_{selected_id}",
                width="stretch",
            )


def render_application_review() -> None:
    apps = list_applications()
    pending_cnt = sum(1 for a in apps if a["status"] == "PENDING")

    render_page_header(
        "Application Processing & Review",
        "Inspect 3-step verification checks, vendor documents, and onboarding decisions.",
        pending_count=pending_cnt,
    )

    if not apps:
        st.info("No vendor applications found. Submit a new application to begin.")
        return

    # 1. COMPACT OVERVIEW STRIP + CONFIRMED APPLICATIONS DRAWER
    confirmed_apps = [a for a in apps if a["status"] in ("APPROVED", "REJECTED")]
    approved_cnt = sum(1 for a in apps if a["status"] == "APPROVED")
    rejected_cnt = sum(1 for a in apps if a["status"] == "REJECTED")

    st.markdown(
        f"""
        <div class="vf-confirmed-strip">
            <div>
                <strong style="color:#0F172A; font-size:0.92rem;">📋 Applications Overview</strong>
                <span style="color:#64748B; font-size:0.82rem; margin-left:0.5rem;">
                    Total: <strong>{len(apps)}</strong> &nbsp;|&nbsp;
                    Finalized: <strong>{len(confirmed_apps)}</strong>
                </span>
            </div>
            <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
                {status_badge(f"Approved: {approved_cnt}")}
                {status_badge(f"Rejected: {rejected_cnt}")}
                {status_badge(f"Pending: {pending_cnt}")}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if confirmed_apps:
        with st.expander(f"✓ Finalized Applications Summary ({len(confirmed_apps)})", expanded=False):
            conf_rows = [
                {
                    "Application ID": ca["application_id"],
                    "Vendor Name": ca.get("legal_name") or "(Unnamed)",
                    "Final Status": ca["status"],
                    "Summary": (str(ca.get("decision_reason") or "").strip().split(".")[0][:60] or ca["status"]),
                    "Date": str(ca.get("updated_at") or ca.get("created_at"))[:10],
                }
                for ca in confirmed_apps
            ]
            st.dataframe(pd.DataFrame(conf_rows), width="stretch", hide_index=True)

    # 2. UNIFIED APPLICATION SELECTOR & HEADER CARD
    app_ids = [a["application_id"] for a in apps]
    default_id = st.session_state.get("selected_application_id")
    if default_id not in app_ids:
        default_id = app_ids[0]

    with st.container(border=True):
        sel_col1, sel_col2 = st.columns([3.2, 1.1])
        with sel_col1:
            selected_id = st.selectbox(
                "Select Application to Inspect",
                app_ids,
                index=app_ids.index(default_id),
                format_func=lambda aid: (
                    f"{aid} — "
                    f"{next((a['legal_name'] or '(Unnamed)' for a in apps if a['application_id'] == aid), aid)} "
                    f"[{next((a['status'] for a in apps if a['application_id'] == aid), '')}]"
                ),
                key="review_app_selector",
            )
            st.session_state["selected_application_id"] = selected_id

        app_row = get_application(selected_id)
        if not app_row:
            st.error("Application record could not be loaded.")
            return

        docs = get_application_documents(selected_id)
        validations = get_validation_results(selected_id)
        logs = get_processing_logs(selected_id)
        history = get_decision_history(selected_id)

        with sel_col2:
            st.markdown("<div style='height:1.72rem;'></div>", unsafe_allow_html=True)
            rerun_clicked = st.button("⚡ Re-Run Pipeline", type="primary", width="stretch", key="rerun_pipeline_btn")

        st.markdown(
            f"""
            <div class="vf-app-meta-strip">
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Vendor Name</span>
                    <span class="vf-meta-val">{html.escape(app_row['legal_name'] or '(Unnamed)')}</span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Application ID</span>
                    <span class="vf-meta-val"><code>{html.escape(app_row['application_id'])}</code></span>
                </div>
                <div class="vf-meta-item">
                    <span class="vf-meta-lbl">Submitted</span>
                    <span class="vf-meta-val">{html.escape(str(app_row['created_at'])[:10])}</span>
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
            """,
            unsafe_allow_html=True,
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

    # 3. CLEAN 3-TAB LAYOUT (Eliminates vertical clutter)
    tab_decision, tab_profile_docs, tab_pipeline = st.tabs(
        [
            "⚖️ Verification & Decision",
            "📄 Profile & Documents",
            "⚡ 12-Stage Pipeline & Audit",
        ]
    )

    # ---------------- TAB 1: VERIFICATION & DECISION ----------------
    with tab_decision:
        render_decision_banner(app_row["status"], app_row.get("decision_reason", ""), selected_id)

        st.markdown("##### 🔍 3-Step Verification Scorecard")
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

        is_finalized = app_row["status"] in ("APPROVED", "REJECTED")
        has_unresolved_checks = any(v["result"] in ("FAIL", "MANUAL_REVIEW") for v in validations)

        if is_finalized:
            with st.container(border=True):
                fin_c1, fin_c2 = st.columns([3, 1.3])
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

                act1, act2, act3, act4, act5 = st.columns(5)
                with act1:
                    if st.button("Mark Reviewed", width="stretch", key=f"act_reviewed_{selected_id}"):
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
                    if st.button("Approve Vendor", type="primary", width="stretch", key=f"act_approve_{selected_id}"):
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

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        # Follow-Up Communication: prominent for Pending/Rejected; tidy expander for Approved
        if app_row["status"] in ("PENDING", "REJECTED", "DRAFT"):
            _render_followup_box(app_row, selected_id)
        else:
            with st.expander("✉️ Follow-Up / Approval Notification Draft", expanded=False):
                _render_followup_box(app_row, selected_id)

    # ---------------- TAB 2: PROFILE & DOCUMENTS ----------------
    with tab_profile_docs:
        p1, p2, p3 = st.columns(3)
        with p1:
            _render_kv_card(
                "🏢 Company Details",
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
                "🆔 Contact & Tax",
                [
                    ("Contact", app_row["contact_person"]),
                    ("Email", app_row["contact_email"]),
                    ("Phone", app_row["contact_phone"]),
                    ("GSTIN", app_row["gstin"]),
                    ("PAN", app_row["pan"]),
                ],
                "teal",
            )
        with p3:
            _render_kv_card(
                "🏦 Banking Details",
                [
                    ("Account Holder", app_row["account_holder_name"]),
                    ("Bank Name", app_row["bank_name"]),
                    ("Account No.", app_row["account_number_masked"]),
                    ("IFSC Code", app_row["ifsc_code"]),
                    ("Account Type", app_row["account_type"]),
                ],
                "indigo",
            )

        st.markdown("<div style='height:0.75rem;'></div>", unsafe_allow_html=True)

        # INTERACTIVE DOCUMENT CHECKLIST
        with st.container(border=True):
            st.markdown("##### 📄 Document Checklist (Click Any Uploaded File to Preview)")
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
                    with c_file:
                        fname = c.get("file_name", "-")
                        if c["upload_status"] == "Uploaded" and fname and fname != "-":
                            is_active = st.session_state.get(preview_key) == fname
                            btn_lbl = f"👁️ Close {fname}" if is_active else f"📄 {fname}"
                            if st.button(btn_lbl, key=f"open_doc_{selected_id}_{idx}", width="stretch"):
                                if is_active:
                                    st.session_state.pop(preview_key, None)
                                else:
                                    st.session_state[preview_key] = fname
                                st.rerun()
                        else:
                            st.caption("No file attached")

            # Inline Document Preview Panel when a file is clicked
            active_fname = st.session_state.get(preview_key)
            if active_fname and active_fname in docs_by_name:
                d_obj = docs_by_name[active_fname]
                st.divider()
                p_hdr, p_dl = st.columns([3, 1.2])
                with p_hdr:
                    st.markdown(f"**📄 Viewing:** `{d_obj['file_name']}` ({d_obj['file_type']} · {d_obj['classified_type']})")
                with p_dl:
                    fpath = d_obj.get("storage_path", "")
                    if fpath and os.path.exists(fpath):
                        with open(fpath, "rb") as fb:
                            st.download_button(
                                "⬇ Download / Open File",
                                data=fb.read(),
                                file_name=d_obj["file_name"],
                                key=f"dl_doc_{selected_id}_{active_fname}",
                                width="stretch",
                            )
                if d_obj.get("file_type") in ("PNG", "JPG", "JPEG") and d_obj.get("storage_path") and os.path.exists(d_obj["storage_path"]):
                    st.image(d_obj["storage_path"], width=480)
                elif d_obj.get("extracted_text"):
                    st.code(d_obj["extracted_text"][:2000], language="text")
                else:
                    st.warning("No selectable text found in this document.")

    # ---------------- TAB 3: 12-STAGE PIPELINE & AUDIT ----------------
    with tab_pipeline:
        st.markdown(f"##### ⚡ 12-Stage Pipeline Log — `{selected_id}` ({app_row['legal_name'] or 'Vendor'})")
        if logs:
            for log_item in logs:
                render_timeline_stage(log_item)
        else:
            st.info("No processing logs recorded yet. Click 'Re-Run Pipeline' above to execute.")

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        with st.expander("🤖 AI Extraction Review & Manual Field Corrections", expanded=False):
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
            with st.expander("📜 Decision Audit History", expanded=False):
                st.dataframe(pd.DataFrame(history), width="stretch", hide_index=True)
