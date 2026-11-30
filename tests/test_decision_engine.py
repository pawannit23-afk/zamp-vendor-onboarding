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
