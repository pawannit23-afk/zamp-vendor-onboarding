"""
Transparent Rule-Based Decision Engine (Step 5).
Python business rules exclusively control the final APPROVED / PENDING / REJECTED decision.
AI never independently approves or rejects vendors.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

_LEGACY_NAME_TO_RULE_ID: Dict[str, str] = {
    "Cross-Source Consistency Check": "CROSS_SOURCE_CONSISTENCY",
    "Mandatory Information & Completeness": "MANDATORY_FIELDS_CHECK",
    "Document Validation — Completeness": "DOCUMENT_COMPLETENESS",
    "Document Validation — Readability & Classification": "DOCUMENT_READABILITY",
    "Document Validation — OCR Extraction": "DOCUMENT_OCR_EXTRACTION",
    "Document Validation — Expiry Check": "DOCUMENT_EXPIRY",
    "Tax Validation — GSTIN Format": "GSTIN_FORMAT_CHECK",
    "Tax Validation — PAN Format": "PAN_FORMAT_CHECK",
    "Tax Validation — PAN & GSTIN Consistency": "PAN_GSTIN_MATCH",
    "Tax Validation — GST State Consistency": "GST_STATE_MATCH",
    "Tax Validation — International Tax ID": "INTERNATIONAL_TAX_ID_CHECK",
    "Banking Validation — IFSC Format": "IFSC_VALIDATION",
    "Banking Validation — IFSC & Bank Name Match": "IFSC_BANK_MATCH",
    "Banking Validation — Account Name Match": "BANK_ACCOUNT_VALIDATION",
    "Duplicate Vendor Detection": "DUPLICATE_VENDOR_CHECK",
}

_PENDING_GUARD_RULE_IDS = {
    "DOCUMENT_OCR_EXTRACTION",
    "DOCUMENT_READABILITY",
    "DOCUMENT_AUTHENTICITY",
    "DOCUMENT_COMPLETENESS",
    "MANDATORY_FIELDS_CHECK",
}


def _resolve_rule_id(validation: Dict[str, Any]) -> str:
    """Resolves machine-readable rule_id with fallback to validation_name / rule_name for legacy records."""
    rule_id = str(validation.get("rule_id") or "").strip().upper()
    if rule_id:
        return rule_id
    name = str(validation.get("validation_name") or validation.get("rule_name") or "").strip()
    if name in _LEGACY_NAME_TO_RULE_ID:
        return _LEGACY_NAME_TO_RULE_ID[name]
    if name.startswith("Authenticity Check"):
        return "DOCUMENT_AUTHENTICITY"
    return ""


def generate_decision(
    application_id: str,
    validation_results: List[Dict[str, str]],
    ai_extraction_failed: bool = False,
    ocr_failed: bool = False,
    missing_mandatory_docs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Computes the final onboarding decision from deterministic validation results.
    """
    passed = [v for v in validation_results if v.get("result") == "PASS"]
    failed = [v for v in validation_results if v.get("result") == "FAIL"]
    manual_reviews = [v for v in validation_results if v.get("result") == "MANUAL_REVIEW"]
    warnings = [v for v in validation_results if v.get("result") == "WARNING"]

    required_actions = [
        v["suggested_action"]
        for v in (failed + manual_reviews + warnings)
        if v.get("suggested_action") and v["suggested_action"] != "None."
    ]
    if missing_mandatory_docs:
        required_actions.append(f"Upload missing mandatory documents: {', '.join(missing_mandatory_docs)}.")
    if ocr_failed:
        required_actions.append("Inspect unreadable/scanned documents manually or request clearer copies.")

    has_cross_doc_conflict = any(
        _resolve_rule_id(v) == "CROSS_SOURCE_CONSISTENCY" and v.get("result") in ("MANUAL_REVIEW", "FAIL")
        for v in validation_results
    )
    has_pending_guard_issue = any(
        _resolve_rule_id(v) in _PENDING_GUARD_RULE_IDS and v.get("result") not in ("PASS", "FAIL")
        for v in validation_results
    )
    missing_docs_flag = bool(missing_mandatory_docs)

    if failed:
        status = "REJECTED"
        human_review_required = False
        reason = " ".join(f["explanation"] for f in failed if f.get("explanation"))
    elif has_cross_doc_conflict:
        status = "FLAGGED"
        human_review_required = True
        reasons = [v["explanation"] for v in (manual_reviews + warnings) if v.get("explanation")]
        reason = " ".join(reasons) or "Cross-source consistency conflict detected and flagged for human review."
    elif (
        manual_reviews
        or warnings
        or ai_extraction_failed
        or ocr_failed
        or missing_docs_flag
        or has_pending_guard_issue
        or not validation_results
    ):
        status = "PENDING"
        human_review_required = True
        reasons = [v["explanation"] for v in (manual_reviews + warnings) if v.get("explanation")]
        if missing_docs_flag and not any("missing" in r.lower() for r in reasons):
            reasons.append(f"Missing mandatory documents: {', '.join(missing_mandatory_docs or [])}.")
        if ocr_failed and not any("ocr" in r.lower() or "readable" in r.lower() for r in reasons):
            reasons.append("Document OCR extraction failed and requires manual review.")
        if ai_extraction_failed and not reasons:
            reasons.append("Automatic document reading encountered an issue and requires manual review.")
        if not validation_results and not reasons:
            reasons.append("No validation checks were completed; manual review required before approval.")
        reason = " ".join(reasons)
    else:
        status = "APPROVED"
        human_review_required = False
        reason = "All required company, tax, banking, duplicate, and document checks passed."

    return {
        "status": status,
        "decision_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "application_id": application_id,
        "reason": reason,
        "passed_validations": passed,
        "failed_validations": failed,
        "warnings": warnings + manual_reviews,
        "required_actions": list(dict.fromkeys(required_actions)),
        "human_review_required": human_review_required,
    }
