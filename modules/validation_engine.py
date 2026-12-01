"""
Deterministic Python Validation Engine (Step 4).
Completely separated from AI extraction. Executes repeatable business rules across
mandatory fields, tax formats, banking checks, duplicates, documents, and cross-source consistency.
"""

from __future__ import annotations

import difflib
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from config import DB_PATH, INDIAN_GST_STATE_CODES
from modules.duplicate_detector import check_duplicates, normalize_company_name
from modules.external_verification import run_document_authenticity_checks



def _result_row(
    name: str,
    result: str,
    explanation: str,
    evidence: str = "",
    suggested_action: str = "None.",
) -> Dict[str, str]:
    return {
        "validation_name": name,
        "result": result,  # PASS, FAIL, WARNING, MANUAL_REVIEW
        "explanation": explanation,
        "evidence": evidence,
        "suggested_action": suggested_action,
    }


def validate_mandatory_fields(
    app_data: Dict[str, Any],
    missing_docs: List[str],
) -> Dict[str, str]:
    country = str(app_data.get("country", "India")).strip()
    required_pairs = [
        ("legal_name", "Legal company name"),
        ("contact_person", "Contact person"),
        ("contact_email", "Contact email"),
        ("contact_phone", "Contact phone"),
        ("account_holder_name", "Bank account holder name"),
        ("bank_name", "Bank name"),
    ]
    if not app_data.get("account_number_masked") and not app_data.get("account_number"):
        required_pairs.append(("account_number", "Bank account number"))
    if country == "India":
        required_pairs.extend([
            ("gstin", "GSTIN"),
            ("pan", "PAN"),
            ("ifsc_code", "IFSC code"),
        ])

    missing_fields = [label for key, label in required_pairs if not str(app_data.get(key, "")).strip()]

    email = str(app_data.get("contact_email", "")).strip()
    email_ok = bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)) if email else True

    if missing_fields or missing_docs or not email_ok:
        issues = []
        if missing_fields:
            issues.append(f"missing information ({', '.join(missing_fields)})")
        if not email_ok:
            issues.append("invalid contact email format")
        if missing_docs:
            issues.append(f"missing required documents ({', '.join(missing_docs)})")
        return _result_row(
            "Mandatory Information & Completeness",
            "MANUAL_REVIEW",
            f"Some information needs correction or is incomplete: {'; '.join(issues)}.",
            evidence=f"Missing fields: {len(missing_fields)} | Missing docs: {len(missing_docs)}",
            suggested_action="Request missing details or documents from the vendor.",
        )

    return _result_row(
        "Mandatory Information & Completeness",
        "PASS",
        "All required company, contact, tax, banking fields, and mandatory documents are provided.",
        evidence="All mandatory fields and document slots populated.",
    )


def validate_tax_details(app_data: Dict[str, Any]) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    country = str(app_data.get("country", "India")).strip()
    tax_country = str(app_data.get("tax_country", country)).strip()
    gstin = str(app_data.get("gstin", "")).strip().upper()
    pan = str(app_data.get("pan", "")).strip().upper()
    declared_state = str(app_data.get("state", "")).strip()

    if tax_country == "India" or country == "India":
        # 1. GSTIN Format
        if not gstin:
            results.append(
                _result_row(
                    "Tax Validation — GSTIN Format",
                    "MANUAL_REVIEW",
                    "GSTIN is missing and needs to be provided for Indian tax registration.",
                    evidence="GSTIN field is empty.",
                    suggested_action="Ask the vendor to provide their 15-character GSTIN.",
                )
            )
        elif not re.fullmatch(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", gstin):
            results.append(
                _result_row(
                    "Tax Validation — GSTIN Format",
                    "MANUAL_REVIEW",
                    f"GSTIN '{gstin}' does not match the standard 15-character Indian GST format.",
                    evidence=f"Submitted GSTIN: {gstin}",
                    suggested_action="Verify the GSTIN against the GST registration certificate.",
                )
            )
        else:
            results.append(
                _result_row(
                    "Tax Validation — GSTIN Format",
                    "PASS",
                    f"GSTIN '{gstin}' matches the 15-character Indian GST format (format check only; not government-verified).",
                    evidence=f"GSTIN: {gstin}",
                )
            )

        # 2. PAN Format
        if not pan:
            results.append(
                _result_row(
                    "Tax Validation — PAN Format",
                    "MANUAL_REVIEW",
                    "PAN is missing and is required for Indian vendor onboarding.",
                    evidence="PAN field is empty.",
                    suggested_action="Ask the vendor to provide their 10-character PAN.",
                )
            )
        elif not re.fullmatch(r"^[A-Z]{5}[0-9]{4}[A-Z]$", pan):
            results.append(
                _result_row(
                    "Tax Validation — PAN Format",
                    "MANUAL_REVIEW",
                    f"PAN '{pan}' does not match the standard 10-character Indian PAN format.",
                    evidence=f"Submitted PAN: {pan}",
                    suggested_action="Verify the PAN against the uploaded PAN document.",
                )
            )
        else:
            results.append(
                _result_row(
                    "Tax Validation — PAN Format",
                    "PASS",
                    f"PAN '{pan}' matches the 10-character Indian PAN format (format check only).",
                    evidence=f"PAN: {pan}",
                )
            )

        # 3. Embedded PAN & State Consistency
        if len(gstin) == 15 and len(pan) == 10 and re.fullmatch(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", gstin):
            embedded_pan = gstin[2:12]
            if embedded_pan != pan:
                results.append(
                    _result_row(
                        "Tax Validation — PAN & GSTIN Consistency",
                        "MANUAL_REVIEW",
                        f"The PAN embedded in GSTIN ({embedded_pan}) does not match the declared PAN ({pan}).",
                        evidence=f"GSTIN: {gstin} vs PAN: {pan}",
                        suggested_action="Confirm which PAN/GSTIN belongs to this legal entity.",
                    )
                )
            else:
                results.append(
                    _result_row(
                        "Tax Validation — PAN & GSTIN Consistency",
                        "PASS",
                        "The PAN embedded in the GSTIN matches the submitted PAN.",
                        evidence=f"Embedded PAN: {embedded_pan}",
                    )
                )

            state_code = gstin[:2]
            expected_state = INDIAN_GST_STATE_CODES.get(state_code)
            if expected_state and declared_state:
                if expected_state.lower() != declared_state.lower():
                    results.append(
                        _result_row(
                            "Tax Validation — GST State Consistency",
                            "WARNING",
                            f"GSTIN state code '{state_code}' corresponds to {expected_state}, which differs from declared state '{declared_state}'.",
                            evidence=f"State Code {state_code} ({expected_state}) vs Declared ({declared_state})",
                            suggested_action="Confirm whether the vendor is billing from a branch in a different state.",
                        )
                    )
                else:
                    results.append(
                        _result_row(
                            "Tax Validation — GST State Consistency",
                            "PASS",
                            f"GSTIN state code '{state_code}' matches declared state ({declared_state}).",
                            evidence=f"State: {declared_state}",
                        )
                    )
    else:
        if gstin or pan:
            results.append(
                _result_row(
                    "Tax Validation — International Tax ID",
                    "PASS",
                    f"Tax registration identifier recorded for {tax_country}.",
                    evidence=f"Tax ID: {gstin or pan}",
                )
            )
        else:
            results.append(
                _result_row(
                    "Tax Validation — International Tax ID",
                    "MANUAL_REVIEW",
                    f"Tax registration ID is missing for {tax_country}.",
                    suggested_action="Request tax registration details from the vendor.",
                )
            )

    return results


def validate_banking_details(app_data: Dict[str, Any]) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    country = str(app_data.get("country", "India")).strip()
    ifsc = str(app_data.get("ifsc_code", "")).strip().upper()
    legal_name = str(app_data.get("legal_name", "")).strip()
    holder_name = str(app_data.get("account_holder_name", "")).strip()

    if country == "India":
        if not ifsc:
            results.append(
                _result_row(
                    "Banking Validation — IFSC Format",
                    "MANUAL_REVIEW",
                    "IFSC code is missing and is required for Indian bank transfers.",
                    suggested_action="Request the 11-character IFSC code from the vendor's bank proof.",
                )
            )
        elif not re.fullmatch(r"^[A-Z]{4}0[A-Z0-9]{6}$", ifsc):
            results.append(
                _result_row(
                    "Banking Validation — IFSC Format",
                    "MANUAL_REVIEW",
                    f"IFSC code '{ifsc}' does not match the 11-character RBI format (4 letters, '0', 6 alphanumeric).",
                    evidence=f"Submitted IFSC: {ifsc}",
                    suggested_action="Verify the IFSC code on the vendor's cancelled cheque.",
                )
            )
        else:
            results.append(
                _result_row(
                    "Banking Validation — IFSC Format",
                    "PASS",
                    f"IFSC code '{ifsc}' matches the standard RBI format (format check only; bank ownership not externally verified).",
                    evidence=f"IFSC: {ifsc}",
                )
            )
            # Live Razorpay IFSC registry + Bank Name match check
            bank_name = str(app_data.get("bank_name", "")).strip()
            if bank_name:
                rbi_bank = ""
                ifsc_not_found = False
                try:
                    import requests
                    resp = requests.get(f"https://ifsc.razorpay.com/{ifsc}", timeout=3.5)
                    if resp.status_code == 404:
                        ifsc_not_found = True
                    elif resp.status_code == 200:
                        rbi_bank = str((resp.json() or {}).get("BANK") or "").strip()
                except Exception:
                    pass

                if ifsc_not_found:
                    results.append(
                        _result_row(
                            "Banking Validation — IFSC & Bank Name Match",
                            "MANUAL_REVIEW",
                            f"IFSC code '{ifsc}' was not found in the RBI/NPCI IFSC registry.",
                            evidence=f"Submitted IFSC: {ifsc} | Bank: {bank_name}",
                            suggested_action="Verify the IFSC code on the vendor's cancelled cheque.",
                        )
                    )
                elif rbi_bank:
                    norm_sub = re.sub(r"[^a-z0-9\s]", " ", bank_name.lower()).split()
                    norm_rbi = re.sub(r"[^a-z0-9\s]", " ", rbi_bank.lower()).split()
                    stop = {"bank", "of", "india", "ltd", "limited", "the"}
                    sub_tokens = {t for t in norm_sub if t not in stop and len(t) > 1}
                    rbi_tokens = {t for t in norm_rbi if t not in stop and len(t) > 1}
                    if sub_tokens and rbi_tokens and not (sub_tokens & rbi_tokens):
                        results.append(
                            _result_row(
                                "Banking Validation — IFSC & Bank Name Match",
                                "MANUAL_REVIEW",
                                f"Submitted Bank Name ('{bank_name}') does not match the bank for IFSC '{ifsc}' ('{rbi_bank}').",
                                evidence=f"Form Bank: {bank_name} | IFSC Registry Bank: {rbi_bank}",
                                suggested_action="Confirm the bank name and IFSC code on the cancelled cheque.",
                            )
                        )

    # Account holder vs Legal company name comparison
    if not holder_name or not legal_name:
        results.append(
            _result_row(
                "Banking Validation — Account Name Match",
                "MANUAL_REVIEW",
                "Cannot compare bank account holder name with legal company name because one or both are missing.",
                suggested_action="Provide both legal company name and bank account holder name.",
            )
        )
    else:
        norm_legal = normalize_company_name(legal_name)
        norm_holder = normalize_company_name(holder_name)
        ratio = difflib.SequenceMatcher(None, norm_legal, norm_holder).ratio() if norm_legal and norm_holder else 0.0

        if norm_legal == norm_holder or ratio >= 0.90:
            results.append(
                _result_row(
                    "Banking Validation — Account Name Match",
                    "PASS",
                    "Bank account holder name matches the vendor's legal company name.",
                    evidence=f"Legal: '{legal_name}' | Bank Holder: '{holder_name}' ({round(ratio * 100)}% match)",
                )
            )
        elif ratio >= 0.50:
            results.append(
                _result_row(
                    "Banking Validation — Account Name Match",
                    "MANUAL_REVIEW",
                    f"Bank account holder name ('{holder_name}') only partially matches legal name ('{legal_name}').",
                    evidence=f"Similarity: {round(ratio * 100)}%",
                    suggested_action="Request a trade name / DBA proof or stamped bank letter confirming account linkage.",
                )
            )
        else:
            results.append(
                _result_row(
                    "Banking Validation — Account Name Match",
                    "MANUAL_REVIEW",
                    f"Bank account holder name ('{holder_name}') differs significantly from legal company name ('{legal_name}').",
                    evidence=f"Similarity: {round(ratio * 100)}%",
                    suggested_action="Hold payment setup and request verified corporate bank documentation from the vendor.",
                )
            )

    return results


def validate_documents_and_consistency(
    app_data: Dict[str, Any],
    uploaded_docs: List[Dict[str, Any]],
    checklist_info: Dict[str, Any],
    ai_extraction: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, str]]:
    results: List[Dict[str, str]] = []
    unreadable = checklist_info.get("unrecognized_docs", [])
    missing_docs = checklist_info.get("missing_mandatory", [])

    # 1. Document Readability & Classification
    if unreadable:
        results.append(
            _result_row(
                "Document Validation — Readability & Classification",
                "MANUAL_REVIEW",
                f"We could not read or recognize some uploaded documents ({', '.join(unreadable)}).",
                evidence=f"Flagged files: {', '.join(unreadable)}",
                suggested_action="Review the flagged document manually or request a clearer copy from the vendor.",
            )
        )
    elif uploaded_docs:
        results.append(
            _result_row(
                "Document Validation — Readability & Classification",
                "PASS",
                f"All {len(uploaded_docs)} uploaded document(s) are readable and classified.",
                evidence=f"Documents checked: {len(uploaded_docs)}",
            )
        )

    # 2. Expiry & Tampering check inside document text
    expired_docs: List[str] = []
    combined_doc_text = ""
    for doc in uploaded_docs:
        txt = str(doc.get("extracted_text", ""))
        combined_doc_text += f"\n{txt}"
        if "expired" in txt.lower() or "lapsed" in txt.lower():
            expired_docs.append(doc.get("file_name", "document"))
        else:
            for m in re.findall(r"(?:expir(?:y|ation)|valid\s+(?:until|through))\s*[:.-]?\s*(202\d-[01]\d-[0-3]\d)", txt, re.IGNORECASE):
                try:
                    if datetime.strptime(m, "%Y-%m-%d").date() < date.today():
                        expired_docs.append(f"{doc.get('file_name')} (expired {m})")
                except ValueError:
                    pass

    if expired_docs:
        results.append(
            _result_row(
                "Document Validation — Expiry Check",
                "MANUAL_REVIEW",
                f"One or more supporting documents appear expired: {', '.join(expired_docs)}.",
                evidence="Detected past expiration date or expired status in document text.",
                suggested_action="Request a current, renewed document from the vendor.",
            )
        )

    # 3. Cross-source Consistency (Form vs. Document Text & AI Extraction)
    conflicts: List[str] = []
    form_gstin = str(app_data.get("gstin", "")).strip().upper()
    form_pan = str(app_data.get("pan", "")).strip().upper()
    form_name = str(app_data.get("legal_name", "")).strip()

    if combined_doc_text.strip():
        doc_gstins = set(re.findall(r"\b([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b", combined_doc_text.upper()))
        if form_gstin and doc_gstins and form_gstin not in doc_gstins:
            conflicts.append(f"Form GSTIN ({form_gstin}) conflicts with GSTIN found in uploaded document ({', '.join(sorted(doc_gstins))})")

        # Check PAN in PAN document specifically
        for doc in uploaded_docs:
            if doc.get("classified_type") == "PAN Document" and doc.get("extracted_text"):
                doc_pans = set(re.findall(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b", doc["extracted_text"].upper()))
                if form_pan and doc_pans and form_pan not in doc_pans:
                    conflicts.append(f"Form PAN ({form_pan}) conflicts with PAN found on PAN document ({', '.join(sorted(doc_pans))})")

            if doc.get("classified_type") == "Cancelled Cheque / Bank Proof" and doc.get("extracted_text"):
                cheque_txt = doc["extracted_text"].upper()
                form_ifsc = str(app_data.get("ifsc_code", "")).strip().upper()
                doc_ifscs = set(re.findall(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", cheque_txt))
                if form_ifsc and doc_ifscs and form_ifsc not in doc_ifscs:
                    conflicts.append(f"Form IFSC ({form_ifsc}) conflicts with IFSC found on Cancelled Cheque ({', '.join(sorted(doc_ifscs))})")
                form_acct = re.sub(r"\s+", "", str(app_data.get("bank_account_number", "")).strip())
                doc_accts = set(re.findall(r"\b([0-9]{9,18})\b", cheque_txt))
                if form_acct and doc_accts and form_acct not in doc_accts:
                    conflicts.append(f"Form Bank Account ({form_acct}) conflicts with account number found on Cancelled Cheque ({', '.join(sorted(doc_accts))})")

            if doc.get("classified_type") == "GST Certificate" and doc.get("extracted_text"):
                name_m = re.search(r"(?:Legal Name(?:\s+of\s+Business)?)\s*[:.-]?\s*([A-Za-z0-9\s.,&'-]+)", doc["extracted_text"], re.IGNORECASE)
                if name_m and form_name:
                    doc_name = name_m.group(1).split("\n")[0].strip()
                    if normalize_company_name(doc_name) != normalize_company_name(form_name):
                        conflicts.append(f"Form company name ('{form_name}') differs from GST certificate ('{doc_name}')")

    if ai_extraction and ai_extraction.get("status") == "SUCCESS":
        ai_fields = ai_extraction.get("fields", {})
        ai_gstin = str((ai_fields.get("gstin") or {}).get("value") or "").strip().upper()
        ai_pan = str((ai_fields.get("pan") or {}).get("value") or "").strip().upper()
        if form_gstin and ai_gstin and form_gstin != ai_gstin:
            conflicts.append(f"Form GSTIN ({form_gstin}) conflicts with AI-extracted GSTIN ({ai_gstin})")
        if form_pan and ai_pan and form_pan != ai_pan:
            conflicts.append(f"Form PAN ({form_pan}) conflicts with AI-extracted PAN ({ai_pan})")
        if ai_extraction.get("conflicts"):
            conflicts.extend(ai_extraction["conflicts"])

    unreadable_ocr_docs = [
        doc.get("file_name", doc.get("classified_type", "document"))
        for doc in uploaded_docs
        if doc.get("classified_type") in ("PAN Document", "GST Certificate", "Cancelled Cheque / Bank Proof")
        and not str(doc.get("extracted_text") or "").strip()
    ]

    if conflicts:
        results.append(
            _result_row(
                "Cross-Source Consistency Check",
                "MANUAL_REVIEW",
                f"Conflicting information found between the registration form and uploaded documents: {'; '.join(conflicts)}.",
                evidence="; ".join(conflicts),
                suggested_action="Review the uploaded documents alongside the form and confirm accurate values.",
            )
        )
    elif unreadable_ocr_docs:
        results.append(
            _result_row(
                "Document Validation — OCR Extraction",
                "MANUAL_REVIEW",
                f"Could not extract readable text from: {', '.join(unreadable_ocr_docs)}. Manual verification required.",
                evidence=f"Empty OCR text: {', '.join(unreadable_ocr_docs)}",
                suggested_action="Inspect the uploaded document image/PDF manually or request a clearer copy.",
            )
        )
    elif not missing_docs and uploaded_docs:
        results.append(
            _result_row(
                "Cross-Source Consistency Check",
                "PASS",
                "Company name, PAN, GSTIN, and details are consistent across the registration form and documents.",
                evidence="Cross-checked form fields against document contents.",
            )
        )

    return results


def run_all_validations(
    app_data: Dict[str, Any],
    uploaded_docs: List[Dict[str, Any]],
    checklist_info: Dict[str, Any],
    ai_extraction: Optional[Dict[str, Any]] = None,
    db_path: str = DB_PATH,
) -> List[Dict[str, str]]:
    """Executes all deterministic validation modules and returns structured results."""
    all_results: List[Dict[str, str]] = []

    all_results.append(validate_mandatory_fields(app_data, checklist_info.get("missing_mandatory", [])))
    all_results.extend(validate_tax_details(app_data))
    all_results.extend(validate_banking_details(app_data))
    all_results.append(
        check_duplicates(
            application_id=app_data.get("application_id", ""),
            legal_name=app_data.get("legal_name", ""),
            gstin=app_data.get("gstin", ""),
            pan=app_data.get("pan", ""),
            db_path=db_path,
        )
    )
    all_results.extend(validate_documents_and_consistency(app_data, uploaded_docs, checklist_info, ai_extraction))
    all_results.extend(run_document_authenticity_checks(app_data))

    return all_results

