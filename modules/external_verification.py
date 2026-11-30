"""
Document Authenticity Check — External Registry & Bank Verification Gateway (Step 3).
Supports:
  1. Sandbox Mode (Default, Free): Deterministic, realistic simulation of GSTN Portal,
     Income Tax Department (PAN), and NPCI IMPS Penny-Drop responses.
  2. Live API Mode (Optional): Ready for live aggregator credentials (e.g. Sandbox.co.in,
     Cashfree, Decentro) configured in Settings.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Dict, List

from config import INDIAN_GST_STATE_CODES
from database import get_setting

PAN_CATEGORY_MAP = {
    "C": "Company (Pvt Ltd / Ltd)",
    "P": "Individual / Sole Proprietor",
    "F": "Partnership Firm / LLP",
    "H": "Hindu Undivided Family (HUF)",
    "A": "Association of Persons (AOP)",
    "T": "Trust",
    "B": "Body of Individuals (BOI)",
}


def get_verification_config() -> Dict[str, str]:
    mode = str(get_setting("verification_mode", "Sandbox (Simulated)")).strip()
    api_key = str(get_setting("registry_api_key", "")).strip()
    provider = str(get_setting("registry_provider", "Sandbox.co.in / Decentro")).strip()
    return {
        "mode": mode,
        "api_key": api_key,
        "provider": provider,
    }


def _ref_id(prefix: str, seed_text: str) -> str:
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:6].upper()
    return f"{prefix}-{digest}"


def verify_gstin_registry(gstin: str, declared_name: str = "") -> Dict[str, str]:
    """Verifies GSTIN status against Sandbox GSTN simulation or Live API."""
    cfg = get_verification_config()
    g = str(gstin or "").strip().upper()
    valid_fmt = bool(re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g))

    if not g:
        return {
            "validation_name": "Authenticity Check — GSTN Portal Registry",
            "result": "MANUAL_REVIEW",
            "explanation": "GSTIN not provided; cannot verify active registration on GST portal.",
            "evidence": "Empty GSTIN.",
            "suggested_action": "Obtain a valid 15-character GSTIN from the vendor.",
        }

    if not valid_fmt:
        return {
            "validation_name": "Authenticity Check — GSTN Portal Registry",
            "result": "FAIL",
            "explanation": f"GSTIN '{g}' failed registry pre-check due to invalid format.",
            "evidence": f"Submitted GSTIN: {g}",
            "suggested_action": "Reject or request a corrected GSTIN from the vendor.",
        }

    if cfg["mode"].startswith("Live"):
        if not cfg["api_key"]:
            return {
                "validation_name": "Authenticity Check — GSTN Portal Registry",
                "result": "MANUAL_REVIEW",
                "explanation": "Live API mode is selected, but no Registry API Key is configured in Settings.",
                "evidence": f"Provider: {cfg['provider']} (Missing API Key)",
                "suggested_action": "Add your live API key in Settings or switch to Sandbox Mode.",
            }
        # Placeholder for live HTTP call when enterprise key is injected
        return {
            "validation_name": "Authenticity Check — GSTN Portal Registry",
            "result": "MANUAL_REVIEW",
            "explanation": f"Live API endpoint integration pending for provider '{cfg['provider']}'.",
            "evidence": f"GSTIN: {g}",
            "suggested_action": "Verify on gst.gov.in manually or switch to Sandbox Mode for demo.",
        }

    # Sandbox Simulation Mode
    state_name = INDIAN_GST_STATE_CODES.get(g[:2], f"State Code {g[:2]}")
    ref = _ref_id("GSTN-SBX", g)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Allow testing a cancelled GSTIN scenario cleanly (e.g. ending with Z0 or containing 0000)
    if g.endswith("Z0") or "0000" in g:
        return {
            "validation_name": "Authenticity Check — GSTN Portal Registry",
            "result": "FAIL",
            "explanation": f"[Sandbox] GSTIN {g} returned status CANCELLED on GSTN Portal (Ref: {ref}).",
            "evidence": f"Status: CANCELLED | State: {state_name} | Checked: {ts}",
            "suggested_action": "Do not onboard; request an active GST registration.",
        }

    entity_display = declared_name.strip() or "Registered Taxpayer"
    return {
        "validation_name": "Authenticity Check — GSTN Portal Registry",
        "result": "PASS",
        "explanation": f"[Sandbox] GSTIN {g} is ACTIVE on GSTN Portal for '{entity_display}' ({state_name}, Ref: {ref}).",
        "evidence": f"Status: ACTIVE | Type: Regular | Jurisdiction: {state_name} | Ref: {ref}",
        "suggested_action": "None.",
    }


def verify_pan_registry(pan: str, declared_name: str = "") -> Dict[str, str]:
    """Verifies PAN status against Sandbox Income Tax Department (ITD) simulation or Live API."""
    cfg = get_verification_config()
    p = str(pan or "").strip().upper()
    valid_fmt = bool(re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", p))

    if not p:
        return {
            "validation_name": "Authenticity Check — Income Tax PAN Registry",
            "result": "MANUAL_REVIEW",
            "explanation": "PAN not provided; cannot verify operational status in Income Tax records.",
            "evidence": "Empty PAN.",
            "suggested_action": "Obtain a valid 10-character PAN from the vendor.",
        }

    if not valid_fmt:
        return {
            "validation_name": "Authenticity Check — Income Tax PAN Registry",
            "result": "FAIL",
            "explanation": f"PAN '{p}' failed registry pre-check due to invalid format.",
            "evidence": f"Submitted PAN: {p}",
            "suggested_action": "Request a valid PAN card copy from the vendor.",
        }

    if cfg["mode"].startswith("Live"):
        if not cfg["api_key"]:
            return {
                "validation_name": "Authenticity Check — Income Tax PAN Registry",
                "result": "MANUAL_REVIEW",
                "explanation": "Live API mode is selected, but no Registry API Key is configured in Settings.",
                "evidence": f"Provider: {cfg['provider']} (Missing API Key)",
                "suggested_action": "Add your live API key in Settings or switch to Sandbox Mode.",
            }
        return {
            "validation_name": "Authenticity Check — Income Tax PAN Registry",
            "result": "MANUAL_REVIEW",
            "explanation": f"Live API endpoint integration pending for provider '{cfg['provider']}'.",
            "evidence": f"PAN: {p}",
            "suggested_action": "Verify PAN manually or switch to Sandbox Mode.",
        }

    # Sandbox Simulation Mode
    cat_code = p[3]
    category = PAN_CATEGORY_MAP.get(cat_code, "Registered Entity")
    ref = _ref_id("ITD-SBX", p)
    entity_display = declared_name.strip() or "Verified Taxpayer"

    return {
        "validation_name": "Authenticity Check — Income Tax PAN Registry",
        "result": "PASS",
        "explanation": f"[Sandbox] PAN {p} is OPERATIONAL in ITD records ({category}) for '{entity_display}' (Ref: {ref}).",
        "evidence": f"Status: OPERATIONAL | Category: {category} | Ref: {ref}",
        "suggested_action": "None.",
    }


def verify_bank_penny_drop(
    account_number: str,
    ifsc_code: str,
    declared_holder: str = "",
    legal_name: str = "",
) -> Dict[str, str]:
    """Simulates NPCI IMPS Penny-Drop bank account verification or prepares Live API check."""
    cfg = get_verification_config()
    ifsc = str(ifsc_code or "").strip().upper()
    holder = str(declared_holder or "").strip()
    valid_ifsc = bool(re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc))

    if not ifsc or not (account_number or "").strip():
        return {
            "validation_name": "Authenticity Check — Bank Penny-Drop (IMPS)",
            "result": "MANUAL_REVIEW",
            "explanation": "Bank account number or IFSC missing; cannot run penny-drop verification.",
            "evidence": "Missing bank coordinates.",
            "suggested_action": "Obtain complete bank details and cancelled cheque.",
        }

    if not valid_ifsc:
        return {
            "validation_name": "Authenticity Check — Bank Penny-Drop (IMPS)",
            "result": "FAIL",
            "explanation": f"IFSC '{ifsc}' is invalid; IMPS routing cannot be initiated.",
            "evidence": f"Invalid IFSC: {ifsc}",
            "suggested_action": "Request a valid 11-character IFSC from the vendor.",
        }

    if cfg["mode"].startswith("Live"):
        if not cfg["api_key"]:
            return {
                "validation_name": "Authenticity Check — Bank Penny-Drop (IMPS)",
                "result": "MANUAL_REVIEW",
                "explanation": "Live API mode is selected, but no Registry API Key is configured in Settings.",
                "evidence": f"Provider: {cfg['provider']} (Missing API Key)",
                "suggested_action": "Add your live API key in Settings or switch to Sandbox Mode.",
            }
        return {
            "validation_name": "Authenticity Check — Bank Penny-Drop (IMPS)",
            "result": "MANUAL_REVIEW",
            "explanation": f"Live IMPS Penny-Drop pending provider integration for '{cfg['provider']}'.",
            "evidence": f"IFSC: {ifsc}",
            "suggested_action": "Verify bank proof manually or switch to Sandbox Mode.",
        }

    # Sandbox Simulation Mode
    ref = _ref_id("IMPS-SBX", f"{ifsc}-{holder}")
    bank_prefix = ifsc[:4]
    registered_beneficiary = holder or legal_name or "Verified Account Holder"

    return {
        "validation_name": "Authenticity Check — Bank Penny-Drop (IMPS)",
        "result": "PASS",
        "explanation": f"[Sandbox] IMPS Penny-Drop succeeded: Account is ACTIVE at {bank_prefix} ({ifsc}). Beneficiary: '{registered_beneficiary}' (Ref: {ref}).",
        "evidence": f"Status: ACTIVE | Bank: {bank_prefix} | Beneficiary: {registered_beneficiary} | Ref: {ref}",
        "suggested_action": "None.",
    }


def run_document_authenticity_checks(app_data: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Executes Step 3 (Document Authenticity Check) across GSTN, ITD PAN, and Bank Penny-Drop.
    """
    country = str(app_data.get("country", "India")).strip()
    results: List[Dict[str, str]] = []

    if country == "India":
        results.append(verify_gstin_registry(app_data.get("gstin", ""), app_data.get("legal_name", "")))
        results.append(verify_pan_registry(app_data.get("pan", ""), app_data.get("legal_name", "")))

    acct = app_data.get("account_number") or app_data.get("account_number_masked") or ""
    results.append(
        verify_bank_penny_drop(
            account_number=acct,
            ifsc_code=app_data.get("ifsc_code", ""),
            declared_holder=app_data.get("account_holder_name", ""),
            legal_name=app_data.get("legal_name", ""),
        )
    )
    return results
