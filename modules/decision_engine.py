"""
Transparent Rule-Based Decision Engine (Step 5).
Python business rules exclusively control the final APPROVED / PENDING / REJECTED decision.
AI never independently approves or rejects vendors.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List


def generate_decision(
    application_id: str,
    validation_results: List[Dict[str, str]],
    ai_extraction_failed: bool = False,
) -> Dict[str, Any]:
    """
    Computes the final onboarding decision from deterministic validation results.
    """
    passed = [v for v in validation_results if v["result"] == "PASS"]
    failed = [v for v in validation_results if v["result"] == "FAIL"]
    manual_reviews = [v for v in validation_results if v["result"] == "MANUAL_REVIEW"]
    warnings = [v for v in validation_results if v["result"] == "WARNING"]

    required_actions = [
        v["suggested_action"]
        for v in (failed + manual_reviews + warnings)
        if v.get("suggested_action") and v["suggested_action"] != "None."
    ]

    has_cross_doc_conflict = any(
        v.get("rule_name") == "Cross-Source Consistency Check" and v.get("result") in ("MANUAL_REVIEW", "FAIL")
        for v in validation_results
    )

    if failed:
        status = "REJECTED"
        human_review_required = False
        reason = " ".join(f["explanation"] for f in failed)
    elif has_cross_doc_conflict:
        status = "FLAGGED"
        human_review_required = True
        reasons = [v["explanation"] for v in (manual_reviews + warnings)]
        reason = " ".join(reasons)
    elif manual_reviews or warnings or ai_extraction_failed:
        status = "PENDING"
        human_review_required = True
        reasons = [v["explanation"] for v in (manual_reviews + warnings)]
        if ai_extraction_failed and not reasons:
            reasons.append("Automatic document reading encountered an issue and requires manual review.")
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
