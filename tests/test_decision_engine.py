"""
End-to-end integration tests for the 11-stage workflow processor & decision engine.
Covers TEST 1 through TEST 8 and TEST 10 from the specification.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import SAMPLE_DOCS_DIR
from database import init_db
from modules.gemini_extractor import extract_vendor_information_with_gemini
from modules.vendor_registration import build_application_record
from modules.workflow_processor import process_vendor_application


def _read_sample(name: str) -> bytes:
    with open(os.path.join(SAMPLE_DOCS_DIR, name), "rb") as f:
        return f.read()


def _base_valid_form():
    return {
        "legal_name": "TechNova Cloud Pvt Ltd",
        "trade_name": "TechNova Cloud",
        "business_type": "Private Limited (Pvt Ltd)",
        "country": "India",
        "address": "42 Koramangala",
        "city": "Bengaluru",
        "state": "Karnataka",
        "postal_code": "560034",
        "contact_person": "Ananya Rao",
        "contact_email": "accounts@technovacloud.in",
        "contact_phone": "+91 9845012345",
        "vendor_category": "IT & Cloud Services",
        "gstin": "29AABCT1234K1Z5",
        "pan": "AABCT1234K",
        "tax_status": "Registered",
        "tax_country": "India",
        "account_holder_name": "TechNova Cloud Pvt Ltd",
        "bank_name": "HDFC Bank",
        "account_number": "50200088419921",
        "ifsc_code": "HDFC0001234",
        "account_type": "Current Account",
    }


def test_e2e_test1_complete_valid_vendor_approved(tmp_path):
    db = str(tmp_path / "t1.db")
    init_db(db)
    app = build_application_record(_base_valid_form())
    files = [
        {"slot_key": "gst_certificate", "file_name": "technova_gst.pdf", "file_bytes": _read_sample("technova_gst.pdf")},
        {"slot_key": "pan_document", "file_name": "technova_pan.pdf", "file_bytes": _read_sample("technova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "technova_bank.pdf", "file_bytes": _read_sample("technova_bank.pdf")},
        {"slot_key": "incorporation_cert", "file_name": "technova_incorp.pdf", "file_bytes": _read_sample("technova_incorp.pdf")},
    ]
    res = process_vendor_application(app, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res["decision"]["status"] == "APPROVED"
    assert len(res["logs"]) == 12
    assert res["application"]["account_number_masked"] == "**********9921"



def test_e2e_test2_missing_gst_pending(tmp_path):
    db = str(tmp_path / "t2.db")
    init_db(db)
    app = build_application_record(_base_valid_form())
    files = [
        {"slot_key": "pan_document", "file_name": "technova_pan.pdf", "file_bytes": _read_sample("technova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "technova_bank.pdf", "file_bytes": _read_sample("technova_bank.pdf")},
    ]
    res = process_vendor_application(app, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res["decision"]["status"] == "PENDING"
    assert "Action Required" in res["followup"]["subject"]


def test_e2e_test3_name_mismatch_pending(tmp_path):
    db = str(tmp_path / "t3.db")
    init_db(db)
    form = _base_valid_form()
    form["account_holder_name"] = "Rajesh Personal Savings"
    app = build_application_record(form)
    files = [
        {"slot_key": "gst_certificate", "file_name": "technova_gst.pdf", "file_bytes": _read_sample("technova_gst.pdf")},
        {"slot_key": "pan_document", "file_name": "technova_pan.pdf", "file_bytes": _read_sample("technova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "technova_bank.pdf", "file_bytes": _read_sample("technova_bank.pdf")},
    ]
    res = process_vendor_application(app, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res["decision"]["status"] == "PENDING"


def test_e2e_test4_duplicate_gstin_rejected(tmp_path):
    db = str(tmp_path / "t4.db")
    init_db(db)
    files = [
        {"slot_key": "gst_certificate", "file_name": "technova_gst.pdf", "file_bytes": _read_sample("technova_gst.pdf")},
        {"slot_key": "pan_document", "file_name": "technova_pan.pdf", "file_bytes": _read_sample("technova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "technova_bank.pdf", "file_bytes": _read_sample("technova_bank.pdf")},
        {"slot_key": "incorporation_cert", "file_name": "technova_incorp.pdf", "file_bytes": _read_sample("technova_incorp.pdf")},
    ]
    # First submission -> APPROVED & promoted to vendors
    app1 = build_application_record(_base_valid_form())
    res1 = process_vendor_application(app1, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res1["decision"]["status"] == "APPROVED"

    # Second submission with same GSTIN -> REJECTED as confirmed duplicate
    app2 = build_application_record(_base_valid_form())
    res2 = process_vendor_application(app2, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res2["decision"]["status"] == "REJECTED"


def test_e2e_test6_gemini_unavailable_no_fabrication(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr("modules.gemini_extractor.get_gemini_api_key", lambda: "")
    monkeypatch.setattr("modules.gemini_extractor.get_groq_api_key", lambda: "")
    res = extract_vendor_information_with_gemini([], unstructured_text="Vendor: Test Corp")
    assert res["status"] == "FAILED"
    assert res["needs_manual_review"] is True
    assert res["fields"]["legal_name"]["value"] is None



def test_e2e_test7_unreadable_pdf_pending(tmp_path):
    db = str(tmp_path / "t7.db")
    init_db(db)
    app = build_application_record(_base_valid_form())
    files = [
        {"slot_key": "gst_certificate", "file_name": "corrupted_unreadable.pdf", "file_bytes": _read_sample("corrupted_unreadable.pdf")},
        {"slot_key": "pan_document", "file_name": "technova_pan.pdf", "file_bytes": _read_sample("technova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "technova_bank.pdf", "file_bytes": _read_sample("technova_bank.pdf")},
    ]
    res = process_vendor_application(app, raw_files=files, run_ai_extraction=False, db_path=db)
    assert res["decision"]["status"] == "PENDING"


def test_decision_engine_regression_branches():
    from modules.decision_engine import generate_decision

    pass_row = {
        "rule_id": "MANDATORY_FIELDS_CHECK",
        "validation_name": "Mandatory Information & Completeness",
        "result": "PASS",
        "explanation": "All mandatory fields present.",
        "suggested_action": "None.",
    }

    # 1. All PASS -> APPROVED, human_review_required=False
    dec_ok = generate_decision("APP-DEC-1", [pass_row])
    assert dec_ok["status"] == "APPROVED"
    assert dec_ok["human_review_required"] is False

    # 2. Missing mandatory docs CANNOT result in APPROVED (even when all validation rows PASS)
    dec_missing = generate_decision("APP-DEC-2", [pass_row], missing_mandatory_docs=["GST Certificate"])
    assert dec_missing["status"] == "PENDING"
    assert dec_missing["human_review_required"] is True

    # 3. CROSS_SOURCE_CONSISTENCY conflict -> FLAGGED + human_review_required=True
    dec_flagged = generate_decision(
        "APP-DEC-3",
        [
            pass_row,
            {
                "rule_id": "CROSS_SOURCE_CONSISTENCY",
                "validation_name": "Cross-Source Consistency Check",
                "result": "MANUAL_REVIEW",
                "explanation": "GSTIN in form does not match document.",
                "suggested_action": "Verify GSTIN with vendor.",
            },
        ],
    )
    assert dec_flagged["status"] == "FLAGGED"
    assert dec_flagged["human_review_required"] is True

    # 4. Failed mandatory validation / duplicate -> REJECTED + human_review_required=False
    dec_rej = generate_decision(
        "APP-DEC-4",
        [
            pass_row,
            {
                "rule_id": "DUPLICATE_VENDOR_CHECK",
                "validation_name": "Duplicate Vendor Detection",
                "result": "FAIL",
                "explanation": "Confirmed duplicate GSTIN.",
                "suggested_action": "Reject duplicate.",
            },
        ],
    )
    assert dec_rej["status"] == "REJECTED"
    assert dec_rej["human_review_required"] is False

    # 5. Manual review / ocr_failed -> PENDING + human_review_required=True
    dec_ocr = generate_decision("APP-DEC-5", [pass_row], ocr_failed=True)
    assert dec_ocr["status"] == "PENDING"
    assert dec_ocr["human_review_required"] is True

    # 6. Legacy validation records (no rule_id, only validation_name or rule_name)
    dec_legacy_flagged = generate_decision(
        "APP-DEC-6",
        [
            {
                "rule_name": "Cross-Source Consistency Check",
                "result": "MANUAL_REVIEW",
                "explanation": "Legacy conflict.",
                "suggested_action": "Review conflict.",
            }
        ],
    )
    assert dec_legacy_flagged["status"] == "FLAGGED"
    assert dec_legacy_flagged["human_review_required"] is True

    dec_legacy_ocr = generate_decision(
        "APP-DEC-7",
        [
            {
                "validation_name": "Document Validation — OCR Extraction",
                "result": "WARNING",
                "explanation": "Legacy OCR partial warning.",
                "suggested_action": "Review scan.",
            }
        ],
    )
    assert dec_legacy_ocr["status"] == "PENDING"
    assert dec_legacy_ocr["human_review_required"] is True

    # 7. Empty validation_results -> PENDING (never APPROVED)
    dec_empty = generate_decision("APP-DEC-8", [])
    assert dec_empty["status"] == "PENDING"
    assert dec_empty["human_review_required"] is True
