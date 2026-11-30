"""
Application Processing & Review Page.
Displays confirmed application summaries, color-coded vendor profile,
document checklist, highlighted 3-step verification summary with crisp labels,
conditional decision actions (hidden for finalized applications),
and highlighted follow-up communication.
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
            "Mandatory Information & Completeness": "All required docs & fields present",
            "Document Validation — Readability & Classification": "Readable & classified",
            "Document Validation — Expiry Check": "All documents valid",
            "Tax Validation — GSTIN Format": "GSTIN format valid",
            "Tax Validation — PAN Format": "PAN format valid",
            "Tax Validation — PAN & GSTIN Consistency": "PAN matches GSTIN",
            "Tax Validation — GST State Consistency": "State matches GSTIN",
            "Banking Validation — IFSC Format": "IFSC format valid",
            "Banking Validation — Account Name Match": "Account name matches",
            "Duplicate Vendor Detection": "No duplicates found",
            "Cross-Source Consistency Check": "Data consistent across docs",
            "Authenticity Check — GSTN Portal Registry": "GSTIN ACTIVE (Sandbox)",
            "Authenticity Check — Income Tax PAN Registry": "PAN OPERATIONAL (Sandbox)",
            "Authenticity Check — Bank Penny-Drop (IMPS)": "Bank Account ACTIVE (Sandbox)",
        }
        return pass_map.get(name, "Check passed")

    # Non-PASS crisp messages
    if "Mandatory Information" in name:
        m_doc = re.search(r"Missing required documents?:\s*([^.;]+)", exp, re.IGNORECASE)
        if m_doc:
            return f"Missing: {m_doc.group(1).strip()}"
        m_fld = re.search(r"Missing mandatory fields?:\s*([^.;]+)", exp, re.IGNORECASE)
        if m_fld:
            return f"Missing: {m_fld.group(1).strip()}"
        return "Missing required info"

    if "Readability" in name:
        return "Unreadable / unrecognized file"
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
        return "Duplicate GSTIN/PAN" if res == "FAIL" else "Possible duplicate vendor"
    if "Cross-Source" in name:
        return "Form vs doc conflict"
    if "GSTN Portal" in name:
        return "GSTIN CANCELLED" if res == "FAIL" else "GSTN check needed"
    if "PAN Registry" in name:
        return "Invalid PAN" if res == "FAIL" else "PAN check needed"
    if "Bank Penny-Drop" in name:
        return "Invalid IFSC / Bank" if res == "FAIL" else "Bank check needed"

    return exp[:45] + ("..." if len(exp) > 45 else "")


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


def render_application_review() -> None:
    apps = list_applications()
    pending_cnt = sum(1 for a in apps if a["status"] == "PENDING")

    render_page_header(
        "Application Processing & Review",
        "Inspect verification steps, documents, and onboarding decisions.",
        pending_count=pending_cnt,
    )

    if not apps:
        st.info("No vendor applications found. Submit a new application to begin.")
        return

    # CONFIRMED APPLICATIONS SUMMARY BAR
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
                    Confirmed: <strong>{len(confirmed_apps)}</strong>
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
        with st.expander(f"✓ Confirmed Applications Summary ({len(confirmed_apps)} Finalized)", expanded=False):
            conf_rows = []
            for ca in confirmed_apps:
                raw_reason = str(ca.get("decision_reason") or "").strip()
                crisp_reason = raw_reason.split(".")[0][:60] if raw_reason else ("Approved" if ca["status"] == "APPROVED" else "Rejected")
                conf_rows.append(
                    {
                        "Application ID": ca["application_id"],
                        "Vendor Name": ca.get("legal_name") or "(Unnamed)",
                        "Final Status": ca["status"],
                        "Decision Summary": crisp_reason,
                        "Date": str(ca.get("updated_at") or ca.get("created_at"))[:10],
                    }
                )
            st.dataframe(pd.DataFrame(conf_rows), use_container_width=True, hide_index=True)

    # APPLICATION SELECTOR
    app_ids = [a["application_id"] for a in apps]
    default_id = st.session_state.get("selected_application_id")
    if default_id not in app_ids:
        default_id = app_ids[0]

    sel_col1, sel_col2 = st.columns([3, 1])
    with sel_col1:
        selected_id = st.selectbox(
            "Select Application",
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
        st.markdown("<div style='height:1.75rem;'></div>", unsafe_allow_html=True)
        if st.button("Re-Run Live Pipeline", type="primary", use_container_width=True, key="rerun_pipeline_btn"):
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

    # A. APPLICATION HEADER
    with st.container(border=True):
        h1, h2, h3, h4, h5 = st.columns(5)
        h1.markdown(f"**Application ID**\n\n`{app_row['application_id']}`")
        h2.markdown(f"**Vendor Name**\n\n**{app_row['legal_name'] or '(Unnamed)'}**")
        h3.markdown(f"**Submission Date**\n\n{str(app_row['created_at'])[:10]}")
        h4.markdown(f"**Current Status**\n\n{status_badge(app_row['status'])}", unsafe_allow_html=True)
        h5.markdown(f"**Assigned Reviewer**\n\n{app_row.get('assigned_reviewer', 'Procurement Queue')}")

    tab_review, tab_timeline = st.tabs(["Application Review & Decision", "Application Processing (12-Stage Timeline)"])

    # ---------------- TAB 1: APPLICATION REVIEW & DECISION ----------------
    with tab_review:
        # B. COLOR-CODED VENDOR PROFILE
        st.markdown("#### Vendor Profile")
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

        # C. DOCUMENT CHECKLIST (Interactive & Color-Coded)
        with st.container(border=True):
            st.markdown("#### 📄 Document Checklist")
            checklist_info = classify_and_build_checklist(
                docs,
                country=app_row.get("country", "India"),
                vendor_category=app_row.get("vendor_category", ""),
            )

            # Header Row
            h_doc, h_req, h_stat, h_file = st.columns([2.1, 1.0, 1.1, 2.0])
            h_doc.caption("DOCUMENT")
            h_req.caption("REQUIREMENT")
            h_stat.caption("STATUS")
            h_file.caption("FILE (CLICK TO VIEW)")

            preview_key = f"preview_doc_{selected_id}"
            docs_by_name = {d["file_name"]: d for d in docs}

            for idx, c in enumerate(checklist_info["checklist"]):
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
                        if st.button(btn_lbl, key=f"open_doc_{selected_id}_{idx}", use_container_width=True):
                            if is_active:
                                st.session_state.pop(preview_key, None)
                            else:
                                st.session_state[preview_key] = fname
                            st.rerun()
                    else:
                        st.caption("—")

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
                                use_container_width=True,
                            )
                if d_obj.get("file_type") in ("PNG", "JPG", "JPEG") and d_obj.get("storage_path") and os.path.exists(d_obj["storage_path"]):
                    st.image(d_obj["storage_path"], width=480)
                elif d_obj.get("extracted_text"):
                    st.code(d_obj["extracted_text"][:2000], language="text")
                else:
                    st.warning("No selectable text found in this document.")


        # D. HIGHLIGHTED 3-STEP VERIFICATION SUMMARY (CRISP LABELS)
        st.markdown("#### 🔍 3-Step Verification Summary")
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

            def _render_step_block(step_num: int, step_title: str, step_sub: str, items: list) -> None:
                if not items:
                    return
                has_fail = any(i["result"] == "FAIL" for i in items)
                has_warn = any(i["result"] in ("WARNING", "MANUAL_REVIEW") for i in items)
                overall = "FAIL" if has_fail else ("MANUAL_REVIEW" if has_warn else "PASS")

                with st.container(border=True):
                    st.markdown(
                        f"""
                        <div class="vf-step-header vf-step-{step_num}">
                            <div>
                                <div class="vf-step-title">{html.escape(step_title)}</div>
                                <div class="vf-step-sub">{html.escape(step_sub)}</div>
                            </div>
                            <div>{status_badge(overall)}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                    issues = [i for i in items if i["result"] != "PASS"]
                    passed = [i for i in items if i["result"] == "PASS"]

                    for v in issues:
                        vc1, vc2, vc3 = st.columns([2, 0.8, 2.2])
                        with vc1:
                            st.markdown(f"**{v['validation_name'].split('—')[-1].strip()}**")
                        with vc2:
                            st.markdown(status_badge(v["result"]), unsafe_allow_html=True)
                        with vc3:
                            st.markdown(f"**{_crisp_label(v)}**")

                    if passed:
                        if step_num == 3 or not issues:
                            for p in passed:
                                pc1, pc2, pc3 = st.columns([2, 0.8, 2.2])
                                with pc1:
                                    st.markdown(f"{p['validation_name'].split('—')[-1].strip()}")
                                with pc2:
                                    st.markdown(status_badge("PASS"), unsafe_allow_html=True)
                                with pc3:
                                    st.caption(_crisp_label(p))
                        else:
                            with st.expander(f"✓ {len(passed)} Passed Check(s)", expanded=False):
                                for p in passed:
                                    st.markdown(f"✓ **{p['validation_name'].split('—')[-1].strip()}** — {_crisp_label(p)}")

            _render_step_block(
                1,
                "STEP 1 — Document Validation",
                "Uploaded files, readability & expiry",
                step1_checks,
            )
            _render_step_block(
                2,
                "STEP 2 — Data Verification",
                "GSTIN/PAN math, bank name match & duplicates",
                step2_checks,
            )
            _render_step_block(
                3,
                "STEP 3 — Document Authenticity Check",
                "GSTN Portal, PAN Registry & Bank Penny-Drop (Sandbox)",
                step3_checks,
            )
        else:
            st.info("No validation results recorded yet.")

        # E. AI EXTRACTION REVIEW
        with st.expander("🤖 AI Extraction Review & Field Corrections", expanded=False):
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
                    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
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

        # F. DECISION PANEL (Hide Reviewer Actions if Already Finalized)
        st.markdown("#### ⚖️ Decision Summary")
        render_decision_banner(app_row["status"], app_row.get("decision_reason", ""), selected_id)

        is_finalized = app_row["status"] in ("APPROVED", "REJECTED")
        has_unresolved_checks = any(v["result"] in ("FAIL", "MANUAL_REVIEW") for v in validations)

        if is_finalized:
            with st.container(border=True):
                st.markdown(f"**Final Decision Recorded:** {status_badge(app_row['status'])}", unsafe_allow_html=True)
                st.caption("This application has already been finalized. Reviewer action buttons are hidden.")
                with st.expander("Admin Override: Re-open Application for Review", expanded=False):
                    if st.button("Re-open as Pending", key=f"reopen_app_btn_{selected_id}"):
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
                    if st.button("Mark Reviewed", use_container_width=True, key=f"act_reviewed_{selected_id}"):
                        upd = dict(app_row)
                        upd["assigned_reviewer"] = "Procurement Officer (Reviewed)"
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], app_row["status"], "Reviewer Action", "Procurement Officer", rev_note or "Marked as reviewed.")
                        st.success("Marked as reviewed.")
                        st.rerun()
                with act2:
                    if st.button("Request Info", use_container_width=True, key=f"act_req_info_{selected_id}"):
                        upd = dict(app_row)
                        upd["status"] = "PENDING"
                        upd["decision_reason"] = rev_note or "Additional information requested."
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], "PENDING", "Reviewer Action", "Procurement Officer", upd["decision_reason"])
                        st.rerun()
                with act3:
                    if st.button("Escalate", use_container_width=True, key=f"act_escalate_{selected_id}"):
                        upd = dict(app_row)
                        upd["status"] = "PENDING"
                        upd["assigned_reviewer"] = "Compliance Escalation Team"
                        upd["decision_reason"] = rev_note or "Escalated for compliance verification."
                        upsert_application(upd)
                        append_decision_history(selected_id, app_row["status"], "PENDING", "Escalation", "Procurement Officer", upd["decision_reason"])
                        st.rerun()
                with act4:
                    if st.button("Approve Vendor", type="primary", use_container_width=True, key=f"act_approve_{selected_id}"):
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
                    if st.button("Reject", use_container_width=True, key=f"act_reject_{selected_id}"):
                        if not rev_note.strip():
                            st.error("Please enter a rejection reason.")
                        else:
                            upd = dict(app_row)
                            upd["status"] = "REJECTED"
                            upd["decision_reason"] = rev_note.strip()
                            upsert_application(upd)
                            append_decision_history(selected_id, app_row["status"], "REJECTED", "Manual Rejection", "Procurement Officer", rev_note.strip())
                            st.rerun()

        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

        # G. ENTIRE FOLLOW-UP COMMUNICATION WRAPPED INSIDE BLUE BOX
        with st.container(border=True):
            st.markdown('<div class="vf-followup-anchor"></div>', unsafe_allow_html=True)
            st.markdown(f"#### ✉️ Follow-Up Communication — `{selected_id}`")
            st.caption(f"Email draft for **{app_row['legal_name'] or selected_id}** ({app_row['contact_email'] or 'No email provided'}).")
            f_subj = st.text_input("Email Subject", value=app_row.get("followup_subject", ""), key=f"followup_subj_edit_{selected_id}")
            f_msg = st.text_area("Email Body", value=app_row.get("followup_message", ""), height=160, key=f"followup_msg_edit_{selected_id}")
            fc1, fc2 = st.columns(2)
            with fc1:
                if st.button("Mark Ready to Send", type="primary", use_container_width=True, key=f"mark_ready_btn_{selected_id}"):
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
                    use_container_width=True,
                )

        if history:
            with st.expander("Decision Audit History", expanded=False):
                st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)


    # ---------------- TAB 2: 12-STAGE EXECUTION TIMELINE ----------------
    with tab_timeline:
        st.markdown(f"#### Application Processing — `{selected_id}` ({app_row['legal_name'] or 'Vendor'})")
        if logs:
            for log_item in logs:
                render_timeline_stage(log_item)
        else:
            st.info("No processing logs recorded yet. Click 'Re-Run Live Pipeline' above to execute.")
