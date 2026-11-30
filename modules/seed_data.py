"""
Seeds initial synthetic sample data (clearly marked is_sample=1) into SQLite
so the Dashboard, Vendor Directory, and Duplicate Detection work out of the box.
"""

from __future__ import annotations

import os
from typing import Dict, Any

from config import DB_PATH, SAMPLE_DOCS_DIR
from database import get_connection, init_db
from modules.vendor_registration import build_application_record
from modules.workflow_processor import process_vendor_application


def _read_sample_file(filename: str) -> bytes:
    path = os.path.join(SAMPLE_DOCS_DIR, filename)
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    return b""


def seed_initial_sample_data_if_empty(db_path: str = DB_PATH) -> None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM vendor_applications").fetchone()["c"]
        if count > 0:
            return

    # Seed 1 Approved Vendor (Infosense Technologies Pvt Ltd)
    app1 = build_application_record(
        {
            "application_id": "APP-SAMPLE-1001",
            "legal_name": "Infosense Technologies Pvt Ltd",
            "trade_name": "Infosense",
            "business_type": "Private Limited (Pvt Ltd)",
            "country": "India",
            "address": "100 Feet Road, Indiranagar",
            "city": "Bengaluru",
            "state": "Karnataka",
            "postal_code": "560038",
            "website": "https://infosense.co.in",
            "contact_person": "Karan Nair",
            "contact_email": "finance@infosense.co.in",
            "contact_phone": "+91 9900112233",
            "vendor_category": "IT & Cloud Services",
            "description": "Enterprise software and cloud consulting.",
            "gstin": "29AABCI9921K1Z3",
            "pan": "AABCI9921K",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "Infosense Technologies Pvt Ltd",
            "bank_name": "HDFC Bank",
            "account_number": "50200011225512",
            "ifsc_code": "HDFC0000060",
            "account_type": "Current Account",
        },
        submission_method="Structured Form",
        is_sample=True,
    )
    docs1 = [
        {"slot_key": "gst_certificate", "file_name": "infosense_gst.pdf", "file_bytes": _read_sample_file("infosense_gst.pdf")},
        {"slot_key": "pan_document", "file_name": "infosense_pan.pdf", "file_bytes": _read_sample_file("infosense_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "infosense_bank.pdf", "file_bytes": _read_sample_file("infosense_bank.pdf")},
        {"slot_key": "incorporation_cert", "file_name": "infosense_incorp.pdf", "file_bytes": _read_sample_file("infosense_incorp.pdf")},
    ]
    # Note: process without Gemini so startup seeding is instant (<50ms) and offline-safe
    process_vendor_application(app1, raw_files=docs1, run_ai_extraction=False, db_path=db_path)

    # Seed 1 Pending Application (Missing GST Certificate)
    app2 = build_application_record(
        {
            "application_id": "APP-SAMPLE-1002",
            "legal_name": "Mehta Advisory LLP",
            "trade_name": "Mehta Advisory",
            "business_type": "Limited Liability Partnership (LLP)",
            "country": "India",
            "address": "18 Connaught Place",
            "city": "New Delhi",
            "state": "Delhi",
            "postal_code": "110001",
            "contact_person": "Rohan Mehta",
            "contact_email": "rohan@mehtaadvisory.in",
            "contact_phone": "+91 9811054321",
            "vendor_category": "Consulting & Advisory",
            "description": "Financial and compliance advisory.",
            "gstin": "07AABFM5512R1Z2",
            "pan": "AABFM5512R",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "Mehta Advisory LLP",
            "bank_name": "ICICI Bank",
            "account_number": "001105044321",
            "ifsc_code": "ICIC0000104",
            "account_type": "Current Account",
        },
        submission_method="Structured Form",
        is_sample=True,
    )
    docs2 = [
        {"slot_key": "pan_document", "file_name": "mehta_pan.pdf", "file_bytes": _read_sample_file("mehta_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "mehta_bank.pdf", "file_bytes": _read_sample_file("mehta_bank.pdf")},
    ]
    process_vendor_application(app2, raw_files=docs2, run_ai_extraction=False, db_path=db_path)

    # Seed 1 Pending / Manual Review Application (Bank Name Mismatch)
    app3 = build_application_record(
        {
            "application_id": "APP-SAMPLE-1003",
            "legal_name": "Nova Logistics Pvt Ltd",
            "trade_name": "Nova Freight",
            "business_type": "Private Limited (Pvt Ltd)",
            "country": "India",
            "address": "Plot 12, Andheri East",
            "city": "Mumbai",
            "state": "Maharashtra",
            "postal_code": "400069",
            "contact_person": "Vikram Desai",
            "contact_email": "billing@novalogistics.in",
            "contact_phone": "+91 9820098765",
            "vendor_category": "Logistics & Freight",
            "description": "Interstate freight and cold-chain warehousing.",
            "gstin": "27AABCN7712L1Z8",
            "pan": "AABCN7712L",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "Rajesh Kumar Personal Savings",
            "bank_name": "Axis Bank",
            "account_number": "91801003344551",
            "ifsc_code": "UTIB0000245",
            "account_type": "Savings Account",
        },
        submission_method="Structured Form",
        is_sample=True,
    )
    docs3 = [
        {"slot_key": "gst_certificate", "file_name": "nova_gst.pdf", "file_bytes": _read_sample_file("nova_gst.pdf")},
        {"slot_key": "pan_document", "file_name": "nova_pan.pdf", "file_bytes": _read_sample_file("nova_pan.pdf")},
        {"slot_key": "bank_proof", "file_name": "nova_bank_mismatch.pdf", "file_bytes": _read_sample_file("nova_bank_mismatch.pdf")},
        {"slot_key": "incorporation_cert", "file_name": "nova_incorp.pdf", "file_bytes": _read_sample_file("nova_incorp.pdf")},
        {"slot_key": "address_proof", "file_name": "nova_gst.pdf", "file_bytes": _read_sample_file("nova_gst.pdf")},
    ]
    process_vendor_application(app3, raw_files=docs3, run_ai_extraction=False, db_path=db_path)
