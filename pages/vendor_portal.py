"""
Standalone Vendor Self-Service Onboarding Portal.
Accessible exclusively via single-use invitation link (?mode=vendor&token=...)
with sidebar and internal procurement pages completely hidden.
"""

from __future__ import annotations

import html
from typing import Any, Dict

import streamlit as st

import database
from config import (
    ACCOUNT_TYPES,
    APP_NAME,
    BUSINESS_TYPES,
    DOCUMENT_SLOTS,
    SUPPORTED_COUNTRIES,
    VENDOR_CATEGORIES,
)
from database import mask_account_number
from modules.storage_manager import StorageError
from modules.ui_components import status_badge
from modules.vendor_registration import (
    build_application_record,
    get_required_document_slots,
)
from modules.workflow_processor import process_vendor_application

DPDP_CONSENT_LABEL = (
    "I consent to the processing and verification of my business, tax, and banking data "
    "in accordance with the Digital Personal Data Protection (DPDP) Act, 2023"
)


def _render_portal_header(subtitle: str, token: str = "") -> None:
    token_pill = (
        f"<span class='vf-mono' style='background:#EFF6FF; color:#1D4ED8; border:1px solid #BFDBFE; "
        f"border-radius:999px; padding:0.2rem 0.65rem; font-size:0.74rem; font-weight:600;'>"
        f"Invite: {html.escape(token)}</span>"
        if token
        else ""
    )
    st.html(
        f"""
        <div class="vf-portal-header" style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:14px;
             padding:1.25rem 1.6rem; margin-bottom:1.1rem; box-shadow:0 2px 10px rgba(15, 23, 42, 0.04);
             display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.75rem;">
            <div style="display:flex; align-items:center; gap:0.85rem;">
                <div style="width:40px; height:40px; border-radius:10px;
                     background:linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%);
                     color:#FFFFFF; display:flex; align-items:center; justify-content:center;
                     font-weight:700; font-size:1.05rem; flex-shrink:0;">VF</div>
                <div>
                    <div style="font-size:1.2rem; font-weight:700; color:#0F172A; letter-spacing:-0.02em;">
                        {html.escape(APP_NAME)} · Vendor Self-Service Portal
                    </div>
                    <div style="font-size:0.84rem; color:#475569; margin-top:0.12rem;">
                        {html.escape(subtitle)}
                    </div>
                </div>
            </div>
            <div style="display:flex; align-items:center; gap:0.5rem;">
                {token_pill}
            </div>
        </div>
        """
    )


def _render_confirmation_card(app_id: str, vendor_name: str = "") -> None:
    name_line = (
        f" for <strong>{html.escape(vendor_name)}</strong>"
        if vendor_name.strip()
        else ""
    )
    st.html(
        f"""
        <div style="background:#FFFFFF; border:1px solid #BBF7D0; border-left:5px solid #16A34A;
             border-radius:14px; padding:1.75rem 2rem; margin-top:0.5rem;
             box-shadow:0 4px 16px rgba(15, 23, 42, 0.04);">
            <div style="display:flex; align-items:center; gap:0.65rem; margin-bottom:0.65rem;">
                {status_badge("SUBMITTED")}
                <span style="font-size:0.8rem; color:#166534; font-weight:600;">Onboarding Submission Recorded</span>
            </div>
            <h2 style="margin:0 0 0.45rem 0; font-size:1.35rem; color:#0F172A;">
                Thank you! Your vendor onboarding application has been submitted.
            </h2>
            <p style="margin:0 0 1rem 0; font-size:0.92rem; color:#475569; line-height:1.55;">
                Your registration details and compliance documents{name_line} have been received and queued for
                automated verification. This single-use invitation link is now closed and cannot be resubmitted.
            </p>
            <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:10px;
                 padding:0.9rem 1.15rem; display:inline-block;">
                <div style="font-size:0.72rem; font-weight:700; text-transform:uppercase;
                     letter-spacing:0.06em; color:#64748B;">Application Reference ID</div>
                <div class="vf-mono" style="font-size:1.15rem; font-weight:700; color:#1D4ED8; margin-top:0.2rem;">
                    {html.escape(app_id)}
                </div>
            </div>
            <p style="margin:1rem 0 0 0; font-size:0.82rem; color:#64748B;">
                Please retain your Application Reference ID for future correspondence with the procurement team.
            </p>
        </div>
        """
    )


def _init_portal_state(token: str, invitation: Dict[str, Any]) -> None:
    if st.session_state.get("vp_active_token") != token:
        st.session_state["vp_active_token"] = token
        st.session_state["vp_step"] = 1
        st.session_state["vp_docs"] = {}
        st.session_state["vp_submitted_app_id"] = ""
        reopen_id = str(st.query_params.get("reopen") or "").strip()
        reopen_app: Dict[str, Any] = {}
        if reopen_id:
            try:
                bundle = database.get_application_bundle(reopen_id)
                if bundle and bundle.get("application"):
                    reopen_app = bundle["application"]
            except Exception:
                reopen_app = {}
        st.session_state["vp_reopen_id"] = reopen_id if reopen_app else ""
        st.session_state["vp_reopen_reason"] = str(reopen_app.get("decision_reason") or "").strip()
        st.session_state["vp_data"] = {
            "legal_name": str(reopen_app.get("legal_name") or invitation.get("vendor_name") or "").strip(),
            "trade_name": str(reopen_app.get("trade_name") or "").strip(),
            "business_type": reopen_app.get("business_type") or BUSINESS_TYPES[0],
            "country": reopen_app.get("country") or "India",
            "address": str(reopen_app.get("address") or "").strip(),
            "city": str(reopen_app.get("city") or "").strip(),
            "state": str(reopen_app.get("state") or "").strip(),
            "postal_code": str(reopen_app.get("postal_code") or "").strip(),
            "website": str(reopen_app.get("website") or "").strip(),
            "contact_person": str(reopen_app.get("contact_person") or "").strip(),
            "contact_email": str(reopen_app.get("contact_email") or invitation.get("vendor_email") or "").strip(),
            "contact_phone": str(reopen_app.get("contact_phone") or "").strip(),
            "vendor_category": reopen_app.get("vendor_category") or VENDOR_CATEGORIES[0],
            "description": str(reopen_app.get("description") or "").strip(),
            "gstin": str(reopen_app.get("gstin") or "").strip(),
            "pan": str(reopen_app.get("pan") or "").strip(),
            "tax_status": reopen_app.get("tax_status") or "Registered",
            "tax_country": reopen_app.get("tax_country") or "India",
            "account_holder_name": str(reopen_app.get("account_holder_name") or "").strip(),
            "bank_name": str(reopen_app.get("bank_name") or "").strip(),
            "account_number": "",
            "ifsc_code": str(reopen_app.get("ifsc_code") or "").strip(),
            "account_type": reopen_app.get("account_type") or ACCOUNT_TYPES[0],
        }


def _render_portal_doc_slot(slot_key: str, is_req: bool) -> None:
    meta = DOCUMENT_SLOTS[slot_key]
    docs_store = st.session_state["vp_docs"]

    with st.container(border=True):
        up = st.file_uploader(
            meta["label"],
            type=["pdf", "png", "jpg", "jpeg"],
            key=f"vp_uploader_{slot_key}",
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
                    f"{status_badge('Uploaded')} &nbsp;<span class='vf-mono' style='font-size:0.78rem;'>{html.escape(existing['file_name'])}</span>",
                    unsafe_allow_html=True,
                )
            else:
                tag = "Missing" if is_req else "Optional"
                st.markdown(status_badge(tag), unsafe_allow_html=True)
        with c_act:
            if existing:
                if st.button("Remove", key=f"vp_rm_{slot_key}", width="stretch"):
                    del docs_store[slot_key]
                    st.rerun()


def render_vendor_portal(token: str) -> None:
    clean_token = str(token or "").strip()
    get_inv_fn = getattr(database, "get_vendor_invitation", None)
    mark_used_fn = getattr(database, "mark_invitation_used", None)

    if not callable(get_inv_fn) or not callable(mark_used_fn):
        _render_portal_header("Secure external vendor registration portal", clean_token)
        st.error("Vendor invitation service is unavailable until database integration is complete.")
        return

    invitation = get_inv_fn(clean_token) if clean_token else None
    if not invitation:
        _render_portal_header("Secure external vendor registration portal", clean_token)
        st.html(
            """
            <div style="background:#FFFFFF; border:1px solid #FECACA; border-left:4px solid #DC2626;
                 border-radius:12px; padding:1.5rem 1.75rem; margin-top:0.5rem;">
                <h3 style="margin:0 0 0.4rem 0; color:#991B1B; font-size:1.1rem;">
                    Invalid or Expired Invitation Link
                </h3>
                <p style="margin:0; font-size:0.9rem; color:#475569; line-height:1.5;">
                    This vendor onboarding link could not be verified. Please contact your procurement
                    administrator to request a fresh invitation URL.
                </p>
            </div>
            """
        )
        return

    inv_status = str(invitation.get("status") or "").upper()
    if inv_status in ("REVOKED", "DEACTIVATED", "EXPIRED"):
        _render_portal_header("Invitation Link Deactivated", clean_token)
        st.html(
            """
            <div style="background:#FFFFFF; border:1px solid #FECACA; border-left:4px solid #DC2626;
                 border-radius:12px; padding:1.5rem 1.75rem; margin-top:0.5rem;">
                <h3 style="margin:0 0 0.4rem 0; color:#991B1B; font-size:1.1rem;">
                    Invitation Link Deactivated
                </h3>
                <p style="margin:0; font-size:0.9rem; color:#475569; line-height:1.5;">
                    This invitation link has been deactivated by the administrator and can no longer be used.
                </p>
            </div>
            """
        )
        return

    if inv_status == "USED":
        _render_portal_header("Submission Confirmation", clean_token)
        _render_confirmation_card(
            str(invitation.get("application_id") or "SUBMITTED"),
            str(invitation.get("vendor_name") or ""),
        )
        return

    _init_portal_state(clean_token, invitation)
    _render_portal_header(
        "Complete your 5-step company, tax, banking, and compliance document registration.",
        clean_token,
    )

    if st.session_state.get("vp_submitted_app_id"):
        _render_confirmation_card(
            str(st.session_state["vp_submitted_app_id"]),
            str(st.session_state["vp_data"].get("legal_name") or ""),
        )
        return

    # 5-Step Progress Bar
    step_labels = [
        "1. Company Profile",
        "2. Tax & Legal",
        "3. Banking Details",
        "4. Document Uploads",
        "5. Review & Consent",
    ]
    step_cols = st.columns(5)
    for idx, lbl in enumerate(step_labels, start=1):
        with step_cols[idx - 1]:
            btn_type = "primary" if st.session_state["vp_step"] == idx else "secondary"
            if st.button(lbl, type=btn_type, width="stretch", key=f"vp_step_nav_{idx}"):
                st.session_state["vp_step"] = idx
                st.rerun()

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
    form = st.session_state["vp_data"]
    curr_step = st.session_state["vp_step"]

    # STEP 1: COMPANY PROFILE
    if curr_step == 1:
        with st.container(border=True):
            st.markdown("#### 1. Company Profile")
            c1, c2 = st.columns(2)
            with c1:
                form["legal_name"] = st.text_input("Legal Company Name *", value=form.get("legal_name", ""), key="vp_legal_name")
                form["trade_name"] = st.text_input("Trade Name (Optional)", value=form.get("trade_name", ""), key="vp_trade_name")
                form["business_type"] = st.selectbox(
                    "Business Type *",
                    BUSINESS_TYPES,
                    index=BUSINESS_TYPES.index(form["business_type"]) if form.get("business_type") in BUSINESS_TYPES else 0,
                    key="vp_business_type",
                )
                form["country"] = st.selectbox(
                    "Country *",
                    SUPPORTED_COUNTRIES,
                    index=SUPPORTED_COUNTRIES.index(form["country"]) if form.get("country") in SUPPORTED_COUNTRIES else 0,
                    key="vp_country",
                )
                form["address"] = st.text_input("Registered Address", value=form.get("address", ""), key="vp_address")
                form["city"] = st.text_input("City", value=form.get("city", ""), key="vp_city")
            with c2:
                form["state"] = st.text_input("State / Province", value=form.get("state", ""), key="vp_state")
                form["postal_code"] = st.text_input("Postal Code", value=form.get("postal_code", ""), key="vp_postal_code")
                form["website"] = st.text_input("Website (Optional)", value=form.get("website", ""), key="vp_website")
                form["contact_person"] = st.text_input("Contact Person *", value=form.get("contact_person", ""), key="vp_contact_person")
                form["contact_email"] = st.text_input("Contact Email *", value=form.get("contact_email", ""), key="vp_contact_email")
                form["contact_phone"] = st.text_input("Contact Phone *", value=form.get("contact_phone", ""), key="vp_contact_phone")

            form["vendor_category"] = st.selectbox(
                "Vendor Category *",
                VENDOR_CATEGORIES,
                index=VENDOR_CATEGORIES.index(form["vendor_category"]) if form.get("vendor_category") in VENDOR_CATEGORIES else 0,
                key="vp_vendor_category",
            )
            form["description"] = st.text_area("Products / Services Description", value=form.get("description", ""), height=70, key="vp_description")

            if st.button("Next: Tax & Legal →", type="primary", key="vp_next_1"):
                st.session_state["vp_step"] = 2
                st.rerun()

    # STEP 2: TAX & LEGAL
    elif curr_step == 2:
        with st.container(border=True):
            st.markdown("#### 2. Tax & Legal")
            c1, c2 = st.columns(2)
            with c1:
                form["gstin"] = st.text_input(
                    "GSTIN *",
                    value=form.get("gstin", ""),
                    help="15-character GST number (e.g., 29AABCT1234K1Z5) from Form GST REG-06.",
                    key="vp_gstin",
                ).upper()
                form["pan"] = st.text_input(
                    "PAN *",
                    value=form.get("pan", ""),
                    help="10-character Permanent Account Number (e.g., AABCT1234K).",
                    key="vp_pan",
                ).upper()
            with c2:
                tax_statuses = ["Registered", "Unregistered / Exempt", "Composition Scheme"]
                form["tax_status"] = st.selectbox(
                    "Tax Status",
                    tax_statuses,
                    index=tax_statuses.index(form["tax_status"]) if form.get("tax_status") in tax_statuses else 0,
                    key="vp_tax_status",
                )
                form["tax_country"] = st.selectbox(
                    "Tax Country",
                    SUPPORTED_COUNTRIES,
                    index=SUPPORTED_COUNTRIES.index(form["tax_country"]) if form.get("tax_country") in SUPPORTED_COUNTRIES else 0,
                    key="vp_tax_country",
                )

            n1, n2 = st.columns(2)
            with n1:
                if st.button("← Back", width="stretch", key="vp_back_2"):
                    st.session_state["vp_step"] = 1
                    st.rerun()
            with n2:
                if st.button("Next: Banking Details →", type="primary", width="stretch", key="vp_next_2"):
                    st.session_state["vp_step"] = 3
                    st.rerun()

    # STEP 3: BANKING DETAILS
    elif curr_step == 3:
        with st.container(border=True):
            st.markdown("#### 3. Banking Details")
            c1, c2 = st.columns(2)
            with c1:
                form["account_holder_name"] = st.text_input("Account Holder Name *", value=form.get("account_holder_name", ""), key="vp_acct_holder")
                form["bank_name"] = st.text_input("Bank Name *", value=form.get("bank_name", ""), key="vp_bank_name")
                form["account_type"] = st.selectbox(
                    "Account Type *",
                    ACCOUNT_TYPES,
                    index=ACCOUNT_TYPES.index(form["account_type"]) if form.get("account_type") in ACCOUNT_TYPES else 0,
                    key="vp_acct_type",
                )
            with c2:
                form["account_number"] = st.text_input("Account Number *", value=form.get("account_number", ""), type="password", key="vp_acct_num")
                form["ifsc_code"] = st.text_input(
                    "IFSC Code *",
                    value=form.get("ifsc_code", ""),
                    help="11 characters (e.g., HDFC0001234).",
                    key="vp_ifsc",
                ).upper()

            n1, n2 = st.columns(2)
            with n1:
                if st.button("← Back", width="stretch", key="vp_back_3"):
                    st.session_state["vp_step"] = 2
                    st.rerun()
            with n2:
                if st.button("Next: Document Uploads →", type="primary", width="stretch", key="vp_next_3"):
                    st.session_state["vp_step"] = 4
                    st.rerun()

    # STEP 4: DOCUMENT UPLOADS
    elif curr_step == 4:
        st.markdown("#### 4. Document Uploads")
        st.caption("Upload files in PDF, PNG, or JPG format (max 10 MB per file).")
        req_slots = get_required_document_slots(form.get("country", "India"), form.get("vendor_category", ""))

        core_slots = ["gst_certificate", "pan_document", "bank_proof", "incorporation_cert"]
        optional_slots = ["address_proof", "msme_certificate", "other_compliance"]

        g1, g2 = st.columns(2)
        for idx, sk in enumerate(core_slots):
            with (g1 if idx % 2 == 0 else g2):
                _render_portal_doc_slot(sk, sk in req_slots)

        with st.expander("Additional & Optional Documents (Address Proof, MSME, Other)", expanded=any(sk in req_slots for sk in optional_slots)):
            og1, og2 = st.columns(2)
            for idx, sk in enumerate(optional_slots):
                with (og1 if idx % 2 == 0 else og2):
                    _render_portal_doc_slot(sk, sk in req_slots)

        n1, n2 = st.columns(2)
        with n1:
            if st.button("← Back", width="stretch", key="vp_back_4"):
                st.session_state["vp_step"] = 3
                st.rerun()
        with n2:
            if st.button("Next: Review & Consent →", type="primary", width="stretch", key="vp_next_4"):
                st.session_state["vp_step"] = 5
                st.rerun()

    # STEP 5: REVIEW & CONSENT
    elif curr_step == 5:
        st.markdown("#### 5. Review & Consent")
        st.caption("Verify your company, tax, banking, and document details, accept the DPDP Act notice, and submit.")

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
            docs_store = st.session_state["vp_docs"]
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

        st.html(
            """
            <div class="vf-portal-consent" style="background:#EFF6FF; border:1px solid #BFDBFE; border-radius:10px;
                 padding:0.9rem 1.1rem; margin-bottom:0.5rem;">
                <div style="font-size:0.86rem; font-weight:700; color:#1E3A8A; margin-bottom:0.2rem;">
                    🛡️ Data Privacy &amp; Regulatory Consent (DPDP Act, 2023)
                </div>
                <div style="font-size:0.8rem; color:#334155; line-height:1.45;">
                    Submitted business registration, tax identifiers, banking proof, and supporting documents are used
                    solely for vendor onboarding due diligence, statutory compliance checks, and payment master setup.
                </div>
            </div>
            """
        )
        dpdp_consent = st.checkbox(DPDP_CONSENT_LABEL, key="vp_dpdp_consent")

        has_any_core_input = any(
            str(form.get(k, "")).strip()
            for k in ("legal_name", "gstin", "pan", "contact_email", "account_holder_name")
        ) or bool(st.session_state["vp_docs"])

        b1, b2 = st.columns([1, 2])
        with b1:
            if st.button("← Edit Form", width="stretch", key="vp_back_5"):
                st.session_state["vp_step"] = 1
                st.rerun()
        with b2:
            if st.button("Submit Onboarding Application", type="primary", width="stretch", key="vp_submit_btn"):
                if not dpdp_consent:
                    st.error("Please accept the DPDP Act, 2023 data-consent checkbox before submitting.")
                elif not has_any_core_input:
                    st.error("Please enter your vendor details or upload documents before submitting.")
                else:
                    app_record = build_application_record(
                        form,
                        submission_method="Vendor Self-Service",
                        status="SUBMITTED",
                    )
                    raw_files = [
                        {"slot_key": sk, "file_name": fd["file_name"], "file_bytes": fd["file_bytes"]}
                        for sk, fd in st.session_state["vp_docs"].items()
                    ]
                    try:
                        with st.spinner("Submitting and validating your application..."):
                            res = process_vendor_application(
                                app_record,
                                raw_files=raw_files,
                                run_ai_extraction=False,
                            )
                    except StorageError as exc:
                        st.error(f"Document upload failed — please retry or contact procurement support: {exc}")
                    else:
                        app_id = str(res["application"]["application_id"])
                        mark_used_fn(clean_token, app_id)
                        st.session_state["vp_submitted_app_id"] = app_id
                        st.rerun()
