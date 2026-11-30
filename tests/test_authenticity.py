"""
Tests for Step 3: Document Authenticity Check (Sandbox & Live API gateway).
"""

from database import save_setting
from modules.external_verification import (
    run_document_authenticity_checks,
    verify_bank_penny_drop,
    verify_gstin_registry,
    verify_pan_registry,
)


def test_sandbox_authenticity_valid_vendor():
    save_setting("verification_mode", "Sandbox (Simulated)")
    app_data = {
        "country": "India",
        "legal_name": "TechNova Cloud Pvt Ltd",
        "gstin": "29AABCT1234K1Z5",
        "pan": "AABCT1234K",
        "account_number": "50200088419921",
        "ifsc_code": "HDFC0001234",
        "account_holder_name": "TechNova Cloud Pvt Ltd",
    }
    results = run_document_authenticity_checks(app_data)
    assert len(results) == 3
    assert all(r["result"] == "PASS" for r in results)
    assert "GSTN-SBX-" in results[0]["explanation"]
    assert "ITD-SBX-" in results[1]["explanation"]
    assert "IMPS-SBX-" in results[2]["explanation"]


def test_sandbox_cancelled_gstin_fails():
    save_setting("verification_mode", "Sandbox (Simulated)")
    res = verify_gstin_registry("29AABCT1234K1Z0", "Cancelled Corp")
    assert res["result"] == "FAIL"
    assert "CANCELLED" in res["explanation"]


def test_sandbox_pan_and_bank_invalid_formats():
    save_setting("verification_mode", "Sandbox (Simulated)")
    pan_res = verify_pan_registry("BADPAN", "Test")
    assert pan_res["result"] == "FAIL"

    bank_res = verify_bank_penny_drop("123456", "BADIFSC", "Test")
    assert bank_res["result"] == "FAIL"


def test_live_mode_without_api_key_requires_review():
    try:
        save_setting("verification_mode", "Live API")
        save_setting("registry_api_key", "")
        res = verify_gstin_registry("29AABCT1234K1Z5", "TechNova Cloud Pvt Ltd")
        assert res["result"] == "MANUAL_REVIEW"
        assert "no Registry API Key is configured" in res["explanation"]
    finally:
        save_setting("verification_mode", "Sandbox (Simulated)")
