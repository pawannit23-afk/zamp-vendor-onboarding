"""Unit tests for deterministic validation rules (Step 4 & TEST 3, 5, 7, 8, 9)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.document_processor import process_document_upload
from modules.validation_engine import (
    validate_banking_details,
    validate_documents_and_consistency,
    validate_mandatory_fields,
    validate_tax_details,
)


def _valid_app():
    return {
        "application_id": "APP-TEST-01",
        "legal_name": "TechNova Cloud Pvt Ltd",
        "country": "India",
        "state": "Karnataka",
        "contact_person": "Ananya Rao",
        "contact_email": "accounts@technova.in",
        "contact_phone": "+91 9845012345",
        "gstin": "29AABCT1234K1Z5",
        "pan": "AABCT1234K",
        "tax_country": "India",
        "account_holder_name": "TechNova Cloud Pvt Ltd",
        "bank_name": "HDFC Bank",
        "account_number_masked": "**********9921",
        "ifsc_code": "HDFC0001234",
    }


def test_mandatory_fields_missing():
    res = validate_mandatory_fields({}, ["GST Registration Certificate"])
    assert res["result"] == "MANUAL_REVIEW"
    assert "missing information" in res["explanation"]


def test_tax_validation_valid_and_invalid_gstin():
    app = _valid_app()
    res_ok = validate_tax_details(app)
    assert all(r["result"] == "PASS" for r in res_ok)

    app["gstin"] = "INVALID_GST_123"
    res_bad = validate_tax_details(app)
    assert any(r["validation_name"] == "Tax Validation — GSTIN Format" and r["result"] == "MANUAL_REVIEW" for r in res_bad)


def test_tax_pan_gstin_mismatch():
    app = _valid_app()
    app["pan"] = "ZZZZZ9999Z"
    res = validate_tax_details(app)
    assert any(r["validation_name"] == "Tax Validation — PAN & GSTIN Consistency" and r["result"] == "MANUAL_REVIEW" for r in res)


def test_banking_ifsc_and_name_mismatch():
    app = _valid_app()
    app["ifsc_code"] = "HDFC9001234"
    app["account_holder_name"] = "Rajesh Personal Account"
    res = validate_banking_details(app)
    assert any(r["validation_name"] == "Banking Validation — IFSC Format" and r["result"] == "MANUAL_REVIEW" for r in res)
    assert any(r["validation_name"] == "Banking Validation — Account Name Match" and r["result"] == "MANUAL_REVIEW" for r in res)


def test_unreadable_pdf_detection(tmp_path):
    doc = process_document_upload("APP-TEST-CORRUPT", "gst_certificate", "bad.pdf", b"%PDF-1.4\nCORRUPT")
    assert doc["is_readable"] is False
    assert doc["extraction_status"] in ("Unreadable", "EXTRACTION_FAILED")


def test_conflicting_form_vs_document():
    app = _valid_app()
    app["gstin"] = "27ZZZZZ9999Z1Z5"
    docs = [
        {
            "file_name": "technova_gst.pdf",
            "classified_type": "GST Certificate",
            "extracted_text": "Legal Name: TechNova Cloud Pvt Ltd\nGSTIN: 29AABCT1234K1Z5",
            "is_readable": True,
        }
    ]
    res = validate_documents_and_consistency(app, docs, {"missing_mandatory": [], "unrecognized_docs": []})
    assert any(r["validation_name"] == "Cross-Source Consistency Check" and r["result"] == "MANUAL_REVIEW" for r in res)
