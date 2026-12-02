"""
New Vendor Application & Live Verification Workspace.
Structured card intake (Company Profile, Tax & Legal Registration, Banking Details, Document Uploads),
prominent Load Demo Scenario bar, and a 60/40 Two-Column Split Live Execution Workspace.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict

import streamlit as st

from config import (
    ACCOUNT_TYPES,
    BASE_DIR,
    BUSINESS_TYPES,
    DATA_DIR,
    DOCUMENT_SLOTS,
    SUPPORTED_COUNTRIES,
    VENDOR_CATEGORIES,
)
from database import mask_account_number, upsert_application
from modules.data_cache import get_apps_cached
from modules.document_processor import process_document_upload
from modules.storage_manager import StorageError
from modules.ui_components import (
    compute_risk_score,
    engine_tag,
    render_decision_banner,
    render_evidence_table,
    render_page_header,
    render_risk_meter,
    render_timeline_stage,
    status_badge,
)
from modules.vendor_registration import (
    build_application_record,
    generate_application_id,
    get_required_document_slots,
)
from modules.workflow_processor import process_vendor_application


def _init_form_state() -> None:
    if "new_app_data" not in st.session_state:
        st.session_state["new_app_data"] = {
            "legal_name": "",
            "trade_name": "",
            "business_type": BUSINESS_TYPES[0],
            "country": "India",
            "address": "",
            "city": "",
            "state": "",
            "postal_code": "",
            "website": "",
            "contact_person": "",
            "contact_email": "",
            "contact_phone": "",
            "vendor_category": VENDOR_CATEGORIES[0],
            "description": "",
            "gstin": "",
            "pan": "",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "",
            "bank_name": "",
            "account_number": "",
            "ifsc_code": "",
            "account_type": ACCOUNT_TYPES[0],
        }
    if "new_app_docs" not in st.session_state:
        st.session_state["new_app_docs"] = {}
    if "new_app_step" not in st.session_state:
        st.session_state["new_app_step"] = 1
    if "used_ai_autofill" not in st.session_state:
        st.session_state["used_ai_autofill"] = False
    if "live_run_result" not in st.session_state:
        st.session_state["live_run_result"] = None


@st.cache_data(show_spinner=False)
def _load_sample_scenarios() -> Dict[str, Any]:
    path = os.path.join(DATA_DIR, "sample_vendors.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _open_in_applications(application_id: str) -> None:
    st.session_state["selected_application_id"] = application_id
    st.session_state["current_page"] = "Applications"


def _reset_new_app() -> None:
    st.session_state.pop("new_app_data", None)
    st.session_state.pop("new_app_docs", None)
    st.session_state["new_app_step"] = 1
    st.session_state["used_ai_autofill"] = False
    st.session_state["live_run_result"] = None


def _render_doc_slot(slot_key: str, is_req: bool) -> None:
    """Renders a single document upload card with instant status sync."""
    meta = DOCUMENT_SLOTS[slot_key]
    docs_store = st.session_state["new_app_docs"]

    with st.container(border=True):
        up = st.file_uploader(
            meta["label"],
            type=["pdf", "png", "jpg", "jpeg"],
            key=f"uploader_{slot_key}",
            help=meta["helper"],
        )
        if up is not None:
            file_bytes = up.getvalue()
            prev = docs_store.get(slot_key)
            if not prev or prev.get("file_name") != up.name or len(prev.get("file_bytes", b"")) != len(file_bytes):
                docs_store[slot_key] = {"file_name": up.name, "file_bytes": file_bytes}

        existing = docs_store.get(slot_key)
        c_lbl, c_act = st.columns([2.2, 1])
        with c_lbl:
            if existing:
                st.markdown(
                    f"{status_badge('Uploaded')} &nbsp;<span class='vf-mono' style='font-size:0.78rem;'>{existing['file_name']}</span>",
                    unsafe_allow_html=True,
                )
            else:
                tag = "Missing" if is_req else "Optional"
                st.markdown(status_badge(tag), unsafe_allow_html=True)
        with c_act:
            if existing:
                if st.button("Remove", key=f"rm_{slot_key}", width="stretch"):
                    del docs_store[slot_key]
                    st.rerun()


def _render_live_split_workspace(run_res: Dict[str, Any]) -> None:
    """Renders the 60/40 Two-Column Split Live Run Workspace + full-width Side-by-Side Evidence."""
    app_rec = run_res["application"]
    docs = run_res["documents"]
    validations = run_res["validations"]
    decision = run_res["decision"]
    followup = run_res["followup"]
    logs = run_res["logs"]

    top_l, top_r = st.columns([2.8, 2.0])
    with top_l:
        st.html(
            f"<h4 style='margin:0;'>⚡ Live Verification Run · "
            f"<span class='vf-mono' style='font-size:0.95rem; color:#2563EB;'>{app_rec['application_id']}</span></h4>"
        )
    with top_r:
        b_open, b_new = st.columns(2)
        with b_open:
            st.button(
                "Full Review",
                type="primary",
                width="stretch",
                key="live_open_review_btn",
                on_click=_open_in_applications,
                args=(app_rec["application_id"],),
            )
        with b_new:
            st.button(
                "New Run",
                width="stretch",
                key="live_reset_btn",
                on_click=_reset_new_app,
            )

    left_col, right_col = st.columns([3, 2])

    # LEFT (60%): Step-by-Step Pipeline Tracker
    with left_col:
        with st.container(border=True):
            total_ms = round(sum(float(l.get("duration_ms", 0.0) or 0.0) for l in logs), 1)
            st.html(
                f"<div style='font-weight:700; font-size:0.95rem; color:#0F172A;'>"
                f"Execution Pipeline ({len(logs)} Stages) &nbsp;·&nbsp; "
                f"<span class='vf-mono' style='font-size:0.8rem; color:#64748B;'>{total_ms} ms total</span>"
                f"</div>"
            )
            st.divider()
            for stage in logs:
                render_timeline_stage(stage)

    # RIGHT (40%): Decision & Audit Summary Card
    with right_col:
        with st.container(border=True):
            st.markdown("**Decision & Audit Summary**")
            render_decision_banner(decision["status"], decision["reason"], app_rec["application_id"])

            risk_score = compute_risk_score(validations, decision["status"])
            render_risk_meter(risk_score)

            passed_n = sum(1 for v in validations if v.get("result") == "PASS")
            flagged_n = len(validations) - passed_n
            st.html(
                f"<div style='display:flex; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.75rem;'>"
                f"{status_badge(f'Passed: {passed_n}')}"
                f"{status_badge(f'Flagged: {flagged_n}' if flagged_n else 'Zero Issues')}"
                f"</div>"
            )

            if decision["status"] == "APPROVED":
                erp_payload = {
                    "erp_action": "CREATE_OR_UPDATE_VENDOR_MASTER",
                    "vendor_name": app_rec.get("legal_name"),
                    "gstin": app_rec.get("gstin"),
                    "pan": app_rec.get("pan"),
                    "bank_account_masked": app_rec.get("account_number_masked"),
                    "ifsc_code": app_rec.get("ifsc_code"),
                    "risk_score": risk_score,
                    "onboarding_status": "APPROVED",
                }
                with st.container(border=True):
                    st.markdown("**ERP Vendor Master Export Ready**")
                    st.caption("All deterministic & authenticity rules cleared.")
                    st.code(json.dumps(erp_payload, indent=2), language="json")
                    st.download_button(
                        "⬇ Export ERP JSON",
                        data=json.dumps(erp_payload, indent=2),
                        file_name=f"{app_rec['application_id']}_erp_vendor.json",
                        mime="application/json",
                        width="stretch",
                        key="dl_live_erp_json",
                    )
            else:
                with st.container(border=True):
                    st.markdown('<div class="vf-followup-anchor"></div>', unsafe_allow_html=True)
                    st.markdown("**Automated Follow-Up Draft**")
                    st.caption(f"To: `{app_rec.get('contact_email') or 'vendor contact'}`")
                    st.markdown(f"**Subject:** {followup.get('subject', '')}")
                    st.text_area(
                        "Follow-up Body",
                        value=followup.get("message", ""),
                        height=150,
                        key=f"live_followup_{app_rec['application_id']}",
                        label_visibility="collapsed",
                    )

    # Full-width Side-by-Side Evidence Comparison below the split so all 4 columns breathe cleanly
    with st.container(border=True):
        st.markdown("**Side-by-Side Evidence Comparison**")
        render_evidence_table(app_rec, docs, validations)


def render_new_application() -> None:
    _init_form_state()
    pending_cnt = sum(1 for a in get_apps_cached() if a["status"] == "PENDING")

    render_page_header(
        "New Vendor Onboarding",
        "Submit structured vendor details, upload compliance documents, and execute automated verification.",
        pending_count=pending_cnt,
    )

    # PROMINENT LOAD DEMO SCENARIO BAR
    scenarios = _load_sample_scenarios()
    if scenarios:
        st.html(
            """
            <div class="vf-demo-bar">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
                    <div>
                        <strong style="font-size:0.9rem; color:#0F172A;">⚡ Load Demo Scenario</strong>
                        <span style="font-size:0.8rem; color:#475569; margin-left:0.4rem;">
                            Prefill Happy Path or realistic Edge Cases with synthetic GST, PAN &amp; Bank PDFs
                        </span>
                    </div>
                </div>
            </div>
            """
        )
        sc1, sc2 = st.columns([3.4, 1.0])
        with sc1:
            selected_sc = st.selectbox(
                "Choose demo scenario",
                list(scenarios.keys()),
                key="demo_sc_pick",
                label_visibility="collapsed",
            )
        with sc2:
            if st.button("Load Demo", type="primary", width="stretch", key="load_sc_btn"):
                sc_data = scenarios[selected_sc]
                for k, v in sc_data.items():
                    if k != "docs":
                        st.session_state["new_app_data"][k] = v
                loaded_docs = {}
                for slot_k, rel_path in sc_data.get("docs", {}).items():
                    full_path = os.path.join(BASE_DIR, rel_path)
                    if os.path.exists(full_path):
                        with open(full_path, "rb") as f:
                            loaded_docs[slot_k] = {
                                "file_name": os.path.basename(full_path),
                                "file_bytes": f.read(),
                            }
                st.session_state["new_app_docs"] = loaded_docs
                st.session_state["live_run_result"] = None
                st.session_state["new_app_step"] = 5
                st.toast(f"Loaded scenario: {selected_sc}")
                st.rerun()

    # If a live run was just executed, show the 60/40 Split Workspace!
    if st.session_state.get("live_run_result") is not None:
        _render_live_split_workspace(st.session_state["live_run_result"])
        return

    # 5-Step Progress Bar (concise labels to prevent ellipsis truncation)
    step_labels = [
        "1. Company",
        "2. Tax",
        "3. Banking",
        "4. Docs",
        "5. Review",
    ]
    step_cols = st.columns(5)
    for idx, lbl in enumerate(step_labels, start=1):
        with step_cols[idx - 1]:
            btn_type = "primary" if st.session_state["new_app_step"] == idx else "secondary"
            if st.button(lbl, type=btn_type, width="stretch", key=f"step_nav_{idx}"):
                st.session_state["new_app_step"] = idx
                st.rerun()

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
    form = st.session_state["new_app_data"]
    curr_step = st.session_state["new_app_step"]

    # STEP 1: COMPANY PROFILE (+ AI Document Auto-Fill)
    if curr_step == 1:
        with st.container(border=True):
            ai_c1, ai_c2 = st.columns([3.5, 1.2])
            with ai_c1:
                st.markdown(
                    f"**Optional: AI Document Auto-Fill** &nbsp;{engine_tag('AI Vision')}",
                    unsafe_allow_html=True,
                )
                st.caption("Upload vendor PDFs/images or paste unstructured email text to prefill registration fields.")
            with ai_c2:
                show_ai = st.toggle("Enable AI Reader", value=False, key="toggle_ai_autofill")

            if show_ai:
                st.divider()
                u_col1, u_col2 = st.columns(2)
                with u_col1:
                    unstruct_txt = st.text_area(
                        "Paste vendor email or unstructured details (optional)",
                        height=105,
                        key="unstructured_input",
                        placeholder="e.g. Company: TechNova Cloud Pvt Ltd, GSTIN: 29AABCT1234K1Z5...",
                    )
                with u_col2:
                    ai_files = st.file_uploader(
                        "Upload document(s) to read (PDF, PNG, JPG · max 10 MB)",
                        type=["pdf", "png", "jpg", "jpeg"],
                        accept_multiple_files=True,
                        key="ai_multi_upload",
                    )
                if st.button("✨ Auto-Fill Form Fields", type="primary", key="run_ai_extract_btn"):
                    temp_id = generate_application_id()
                    processed = []
                    for uf in ai_files or []:
                        f_bytes = uf.getvalue()
                        slot_guess = "other_compliance"
                        ln = uf.name.lower()
                        if "gst" in ln:
                            slot_guess = "gst_certificate"
                        elif "pan" in ln:
                            slot_guess = "pan_document"
                        elif "bank" in ln or "cheque" in ln:
                            slot_guess = "bank_proof"
                        elif "incorp" in ln:
                            slot_guess = "incorporation_cert"
                        st.session_state["new_app_docs"][slot_guess] = {"file_name": uf.name, "file_bytes": f_bytes}
                        processed.append(process_document_upload(temp_id, slot_guess, uf.name, f_bytes))

                    from modules.gemini_extractor import extract_vendor_information_with_gemini
                    extraction = extract_vendor_information_with_gemini(processed, unstruct_txt)
                    if extraction["status"] == "SUCCESS":
                        st.session_state["used_ai_autofill"] = True
                        for fk, info in extraction["fields"].items():
                            val = info.get("value")
                            if val is not None and fk in form:
                                form[fk] = str(val)
                            elif val is not None and fk == "bank_account_holder":
                                form["account_holder_name"] = str(val)
                        st.success("Fields auto-filled! Review and edit below.")
                    else:
                        st.warning(extraction.get("error") or "Could not auto-fill automatically. Please enter fields below.")

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        with st.container(border=True):
            st.markdown("#### Company Profile")
            c1, c2 = st.columns(2)
            with c1:
                form["legal_name"] = st.text_input("Legal Company Name *", value=form.get("legal_name", ""))
                form["trade_name"] = st.text_input("Trade Name (Optional)", value=form.get("trade_name", ""))
                form["business_type"] = st.selectbox(
                    "Business Type *",
                    BUSINESS_TYPES,
                    index=BUSINESS_TYPES.index(form["business_type"]) if form.get("business_type") in BUSINESS_TYPES else 0,
                )
                form["country"] = st.selectbox(
                    "Country *",
                    SUPPORTED_COUNTRIES,
                    index=SUPPORTED_COUNTRIES.index(form["country"]) if form.get("country") in SUPPORTED_COUNTRIES else 0,
                )
                form["address"] = st.text_input("Registered Address", value=form.get("address", ""))
                form["city"] = st.text_input("City", value=form.get("city", ""))
            with c2:
                form["state"] = st.text_input("State / Province", value=form.get("state", ""))
                form["postal_code"] = st.text_input("Postal Code", value=form.get("postal_code", ""))
                form["website"] = st.text_input("Website (Optional)", value=form.get("website", ""))
                form["contact_person"] = st.text_input("Contact Person *", value=form.get("contact_person", ""))
                form["contact_email"] = st.text_input("Contact Email *", value=form.get("contact_email", ""))
                form["contact_phone"] = st.text_input("Contact Phone *", value=form.get("contact_phone", ""))

            form["vendor_category"] = st.selectbox(
                "Vendor Category *",
                VENDOR_CATEGORIES,
                index=VENDOR_CATEGORIES.index(form["vendor_category"]) if form.get("vendor_category") in VENDOR_CATEGORIES else 0,
            )
            form["description"] = st.text_area("Products / Services Description", value=form.get("description", ""), height=70)

            if st.button("Next: Tax & Legal Registration →", type="primary", key="next_1"):
                st.session_state["new_app_step"] = 2
                st.rerun()

    # STEP 2: TAX & LEGAL REGISTRATION
    elif curr_step == 2:
        with st.container(border=True):
            st.markdown("#### Tax & Legal Registration")
            c1, c2 = st.columns(2)
            with c1:
                form["gstin"] = st.text_input(
                    "GSTIN *",
                    value=form.get("gstin", ""),
                    help="15-character GST number (e.g., 29AABCT1234K1Z5) from Form GST REG-06.",
                ).upper()
                form["pan"] = st.text_input(
                    "PAN *",
                    value=form.get("pan", ""),
                    help="10-character Permanent Account Number (e.g., AABCT1234K).",
                ).upper()
            with c2:
                tax_statuses = ["Registered", "Unregistered / Exempt", "Composition Scheme"]
                form["tax_status"] = st.selectbox(
                    "Tax Status",
                    tax_statuses,
                    index=tax_statuses.index(form["tax_status"]) if form.get("tax_status") in tax_statuses else 0,
                )
                form["tax_country"] = st.selectbox(
                    "Tax Country",
                    SUPPORTED_COUNTRIES,
                    index=SUPPORTED_COUNTRIES.index(form["tax_country"]) if form.get("tax_country") in SUPPORTED_COUNTRIES else 0,
                )

            n1, n2 = st.columns(2)
            with n1:
                if st.button("← Back", width="stretch", key="back_2"):
                    st.session_state["new_app_step"] = 1
                    st.rerun()
            with n2:
                if st.button("Next: Banking Details →", type="primary", width="stretch", key="next_2"):
                    st.session_state["new_app_step"] = 3
                    st.rerun()

    # STEP 3: BANKING DETAILS
    elif curr_step == 3:
        with st.container(border=True):
            st.markdown("#### Banking Details")
            c1, c2 = st.columns(2)
            with c1:
                form["account_holder_name"] = st.text_input("Account Holder Name *", value=form.get("account_holder_name", ""))
                form["bank_name"] = st.text_input("Bank Name *", value=form.get("bank_name", ""))
                form["account_type"] = st.selectbox(
                    "Account Type *",
                    ACCOUNT_TYPES,
                    index=ACCOUNT_TYPES.index(form["account_type"]) if form.get("account_type") in ACCOUNT_TYPES else 0,
                )
            with c2:
                form["account_number"] = st.text_input("Account Number *", value=form.get("account_number", ""), type="password")
                form["ifsc_code"] = st.text_input("IFSC Code *", value=form.get("ifsc_code", ""), help="11 characters (e.g., HDFC0001234).").upper()

            n1, n2 = st.columns(2)
            with n1:
                if st.button("← Back", width="stretch", key="back_3"):
                    st.session_state["new_app_step"] = 2
                    st.rerun()
            with n2:
                if st.button("Next: Document Uploads →", type="primary", width="stretch", key="next_3"):
                    st.session_state["new_app_step"] = 4
                    st.rerun()

    # STEP 4: DOCUMENT UPLOADS
    elif curr_step == 4:
        st.markdown("#### Document Uploads")
        st.caption("Upload files in PDF, PNG, or JPG format (max 10 MB per file).")
        req_slots = get_required_document_slots(form.get("country", "India"), form.get("vendor_category", ""))

        core_slots = ["gst_certificate", "pan_document", "bank_proof", "incorporation_cert"]
        optional_slots = ["address_proof", "msme_certificate", "other_compliance"]

        g1, g2 = st.columns(2)
        for idx, sk in enumerate(core_slots):
            with (g1 if idx % 2 == 0 else g2):
                _render_doc_slot(sk, sk in req_slots)

        with st.expander("Additional & Optional Documents (Address Proof, MSME, Other)", expanded=any(sk in req_slots for sk in optional_slots)):
            og1, og2 = st.columns(2)
            for idx, sk in enumerate(optional_slots):
                with (og1 if idx % 2 == 0 else og2):
                    _render_doc_slot(sk, sk in req_slots)

        n1, n2 = st.columns(2)
        with n1:
            if st.button("← Back", width="stretch", key="back_4"):
                st.session_state["new_app_step"] = 3
                st.rerun()
        with n2:
            if st.button("Next: Review & Live Run →", type="primary", width="stretch", key="next_4"):
                st.session_state["new_app_step"] = 5
                st.rerun()

    # STEP 5: REVIEW & SUBMIT -> LAUNCHES LIVE 60/40 SPLIT WORKSPACE
    elif curr_step == 5:
        st.markdown("#### Review Submission & Execute Pipeline")
        st.caption("Verify the prefilled or entered vendor profile and documents, then launch the automated pipeline.")

        r1, r2 = st.columns(2)
        with r1:
            with st.container(border=True):
                st.markdown("**🏢 Company Profile**")
                st.divider()
                st.markdown(f"**Legal Name:** {form.get('legal_name') or '—'}")
                st.markdown(f"**Business Type:** {form.get('business_type') or '—'}")
                st.markdown(f"**Category:** {form.get('vendor_category') or '—'}")
                st.markdown(f"**Location:** {form.get('city') or '—'}, {form.get('state') or '—'}, {form.get('country') or '—'}")
                st.markdown(f"**Contact:** {form.get('contact_person') or '—'} ({form.get('contact_email') or '—'})")
        with r2:
            with st.container(border=True):
                st.markdown("**🏦 Tax & Banking Registration**")
                st.divider()
                st.markdown(f"**GSTIN:** `{form.get('gstin') or '—'}` &nbsp;|&nbsp; **PAN:** `{form.get('pan') or '—'}`")
                st.markdown(f"**Bank Name:** {form.get('bank_name') or '—'}")
                st.markdown(f"**Account Beneficiary:** {form.get('account_holder_name') or '—'}")
                st.markdown(f"**Account:** `{mask_account_number(form.get('account_number', '')) or '—'}` &nbsp;|&nbsp; **IFSC:** `{form.get('ifsc_code') or '—'}`")

        st.markdown("<div style='height:0.35rem;'></div>", unsafe_allow_html=True)

        with st.container(border=True):
            st.markdown("**📄 Attached Documents**")
            docs_store = st.session_state["new_app_docs"]
            req_slots = get_required_document_slots(form.get("country", "India"), form.get("vendor_category", ""))
            slots_to_show = list(dict.fromkeys(list(req_slots) + list(docs_store.keys())))

            d_col1, d_col2 = st.columns(2)
            for idx, sk in enumerate(slots_to_show):
                fdata = docs_store.get(sk)
                slot_label = DOCUMENT_SLOTS.get(sk, {}).get("label", sk)
                with (d_col1 if idx % 2 == 0 else d_col2):
                    with st.container(border=True):
                        dc_a, dc_b = st.columns([2.2, 1])
                        with dc_a:
                            st.markdown(f"**{slot_label}**")
                            if fdata:
                                st.caption(f"📎 `{fdata['file_name']}`")
                            else:
                                st.caption("No file attached")
                        with dc_b:
                            badge_lbl = "Uploaded" if fdata else ("Missing" if sk in req_slots else "Optional")
                            st.markdown(f"<div style='text-align:right; padding-top:0.2rem;'>{status_badge(badge_lbl)}</div>", unsafe_allow_html=True)

        st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

        has_any_core_input = any(
            str(form.get(k, "")).strip()
            for k in ("legal_name", "gstin", "pan", "contact_email", "account_holder_name")
        ) or bool(st.session_state["new_app_docs"])

        b1, b2, b3 = st.columns([1, 1, 1.8])
        with b1:
            if st.button("← Edit Form", width="stretch", key="back_5"):
                st.session_state["new_app_step"] = 1
                st.rerun()
        with b2:
            if st.button("Save Draft", width="stretch", key="save_draft_btn"):
                if not has_any_core_input:
                    st.error("Please enter vendor details or upload a document first.")
                else:
                    draft_rec = build_application_record(form, submission_method="Structured Form", status="DRAFT")
                    upsert_application(draft_rec)
                    st.success(f"Draft saved (`{draft_rec['application_id']}`).")
        with b3:
            if st.button("⚡ Submit & Verify", type="primary", width="stretch", key="submit_app_btn"):
                if not has_any_core_input:
                    st.error("Empty submission: Please enter vendor details or upload documents before submitting.")
                else:
                    sub_method = "Document & AI-Assisted Extraction" if st.session_state.get("used_ai_autofill") else "Structured Form"
                    app_record = build_application_record(form, submission_method=sub_method, status="SUBMITTED")
                    raw_files = [
                        {"slot_key": sk, "file_name": fd["file_name"], "file_bytes": fd["file_bytes"]}
                        for sk, fd in st.session_state["new_app_docs"].items()
                    ]

                    live_left, live_right = st.columns([3, 2])
                    with live_left:
                        tracker_placeholder = st.empty()
                    with live_right:
                        summary_placeholder = st.empty()
                        with summary_placeholder.container(border=True):
                            st.info("Executing verification pipeline...")

                    streamed = []

                    def on_stage(log_item):
                        streamed.append(log_item)
                        with tracker_placeholder.container(border=True):
                            st.markdown(f"**Live Pipeline Tracker — `{app_record['application_id']}`**")
                            for item in streamed:
                                render_timeline_stage(item)

                    try:
                        res = process_vendor_application(
                            app_record,
                            raw_files=raw_files,
                            unstructured_text=st.session_state.get("unstructured_input", ""),
                            run_ai_extraction=bool(st.session_state.get("used_ai_autofill")),
                            stage_callback=on_stage,
                        )
                    except StorageError as exc:
                        st.error(f"Document storage failed — application could not be submitted: {exc}")
                    else:
                        st.session_state["live_run_result"] = res
                        st.session_state["selected_application_id"] = app_record["application_id"]
                        st.rerun()
