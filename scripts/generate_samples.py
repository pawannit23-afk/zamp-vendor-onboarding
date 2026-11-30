"""
Generates synthetic vendor JSON scenarios and clean PDF/PNG supporting documents
in data/sample_docs/ and data/sample_vendors.json for VendorFlow AI demos and QA.
"""

import json
import os
import sys
from fpdf import FPDF
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import DATA_DIR, SAMPLE_DOCS_DIR


def make_pdf(path: str, title: str, lines: list[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.ln(3)
    pdf.set_draw_color(203, 213, 225)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.ln(5)
    pdf.set_font("Helvetica", size=10)
    pdf.set_text_color(51, 65, 85)
    for line in lines:
        pdf.cell(0, 7, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(path)


def make_cheque_png(path: str, title: str, lines: list[str]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img = Image.new("RGB", (680, 300), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(8, 8), (672, 292)], outline=(203, 213, 225), width=2)
    draw.rectangle([(8, 8), (672, 52)], fill=(239, 246, 255))
    draw.text((24, 22), title, fill=(30, 58, 138))
    y = 74
    for line in lines:
        draw.text((24, y), line, fill=(51, 65, 85))
        y += 30
    img.save(path)


def main() -> None:
    os.makedirs(SAMPLE_DOCS_DIR, exist_ok=True)

    # 1. Valid Vendor (TechNova Cloud Pvt Ltd)
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "technova_gst.pdf"),
        "FORM GST REG-06 - REGISTRATION CERTIFICATE",
        [
            "Legal Name: TechNova Cloud Pvt Ltd",
            "Trade Name: TechNova Cloud",
            "GSTIN: 29AABCT1234K1Z5",
            "Principal Place: Koramangala, Bengaluru, Karnataka - 560034",
            "Status: Active",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "technova_pan.pdf"),
        "INCOME TAX DEPARTMENT - PAN CARD",
        [
            "Permanent Account Number: AABCT1234K",
            "Name: TechNova Cloud Pvt Ltd",
            "Category: Company",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "technova_bank.pdf"),
        "HDFC BANK - CANCELLED CHEQUE",
        [
            "Account Holder: TechNova Cloud Pvt Ltd",
            "Bank Name: HDFC Bank",
            "Account Number: 50200088419921",
            "IFSC Code: HDFC0001234",
            "Account Type: Current Account",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "technova_incorp.pdf"),
        "CERTIFICATE OF INCORPORATION (MCA)",
        [
            "Corporate Identity Number: U72900KA2020PTC123456",
            "Company Name: TechNova Cloud Pvt Ltd",
            "State: Karnataka",
        ],
    )
    make_cheque_png(
        os.path.join(SAMPLE_DOCS_DIR, "technova_cheque.png"),
        "HDFC BANK - CANCELLED CHEQUE (CURRENT A/C)",
        [
            "Account Holder: TechNova Cloud Pvt Ltd",
            "Account No: 50200088419921",
            "IFSC: HDFC0001234",
            "Status: CANCELLED",
        ],
    )

    # 1b. Seed Approved Vendor (Infosense Technologies Pvt Ltd)
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "infosense_gst.pdf"),
        "FORM GST REG-06 - REGISTRATION CERTIFICATE",
        [
            "Legal Name: Infosense Technologies Pvt Ltd",
            "GSTIN: 29AABCI9921K1Z3",
            "Principal Place: 100 Feet Road, Indiranagar, Bengaluru, Karnataka - 560038",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "infosense_pan.pdf"),
        "INCOME TAX DEPARTMENT - PAN CARD",
        [
            "Permanent Account Number: AABCI9921K",
            "Name: Infosense Technologies Pvt Ltd",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "infosense_bank.pdf"),
        "HDFC BANK - CANCELLED CHEQUE",
        [
            "Account Holder: Infosense Technologies Pvt Ltd",
            "Bank Name: HDFC Bank",
            "IFSC Code: HDFC0000060",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "infosense_incorp.pdf"),
        "CERTIFICATE OF INCORPORATION (MCA)",
        [
            "Company Name: Infosense Technologies Pvt Ltd",
            "State: Karnataka",
        ],
    )

    # 2. Missing GST scenario (Mehta Advisory LLP)
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "mehta_pan.pdf"),
        "INCOME TAX DEPARTMENT - PAN CARD",
        [
            "Permanent Account Number: AABFM5512R",
            "Name: Mehta Advisory LLP",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "mehta_bank.pdf"),
        "ICICI BANK - BANK PROOF",
        [
            "Account Holder: Mehta Advisory LLP",
            "Bank Name: ICICI Bank",
            "IFSC Code: ICIC0000104",
        ],
    )

    # 3. Name Mismatch scenario (Nova Logistics vs Nova Transport Partners)
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "nova_gst.pdf"),
        "FORM GST REG-06 - REGISTRATION CERTIFICATE",
        [
            "Legal Name: Nova Logistics Pvt Ltd",
            "GSTIN: 27AABCN7712L1Z8",
            "State: Maharashtra",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "nova_pan.pdf"),
        "INCOME TAX DEPARTMENT - PAN CARD",
        [
            "Permanent Account Number: AABCN7712L",
            "Name: Nova Logistics Pvt Ltd",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "nova_bank_mismatch.pdf"),
        "AXIS BANK - CANCELLED CHEQUE",
        [
            "Account Holder: Rajesh Kumar Personal Savings",
            "Bank Name: Axis Bank",
            "IFSC Code: UTIB0000245",
            "Account Type: Savings Account",
        ],
    )
    make_pdf(
        os.path.join(SAMPLE_DOCS_DIR, "nova_incorp.pdf"),
        "CERTIFICATE OF INCORPORATION (MCA)",
        [
            "Company Name: Nova Logistics Pvt Ltd",
            "State: Maharashtra",
        ],
    )

    # 4. Unreadable / Corrupted PDF
    with open(os.path.join(SAMPLE_DOCS_DIR, "corrupted_unreadable.pdf"), "wb") as f:
        f.write(b"%PDF-1.4\n%%CORRUPTED_BINARY_STREAM_NO_XREF")

    # Save synthetic demo scenarios JSON
    scenarios = {
        "Normal Valid Vendor (Expected: APPROVED)": {
            "legal_name": "TechNova Cloud Pvt Ltd",
            "trade_name": "TechNova Cloud",
            "business_type": "Private Limited (Pvt Ltd)",
            "country": "India",
            "address": "42 Koramangala 4th Block",
            "city": "Bengaluru",
            "state": "Karnataka",
            "postal_code": "560034",
            "website": "https://technovacloud.in",
            "contact_person": "Ananya Rao",
            "contact_email": "accounts@technovacloud.in",
            "contact_phone": "+91 9845012345",
            "vendor_category": "IT & Cloud Services",
            "description": "Enterprise cloud infrastructure and SaaS support.",
            "gstin": "29AABCT1234K1Z5",
            "pan": "AABCT1234K",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "TechNova Cloud Pvt Ltd",
            "bank_name": "HDFC Bank",
            "account_number": "50200088419921",
            "ifsc_code": "HDFC0001234",
            "account_type": "Current Account",
            "docs": {
                "gst_certificate": "data/sample_docs/technova_gst.pdf",
                "pan_document": "data/sample_docs/technova_pan.pdf",
                "bank_proof": "data/sample_docs/technova_bank.pdf",
                "incorporation_cert": "data/sample_docs/technova_incorp.pdf",
            },
        },
        "Missing GST Certificate (Expected: PENDING)": {
            "legal_name": "Mehta Advisory LLP",
            "trade_name": "Mehta Advisory",
            "business_type": "Limited Liability Partnership (LLP)",
            "country": "India",
            "address": "18 Connaught Place",
            "city": "New Delhi",
            "state": "Delhi",
            "postal_code": "110001",
            "website": "",
            "contact_person": "Rohan Mehta",
            "contact_email": "rohan@mehtaadvisory.in",
            "contact_phone": "+91 9811054321",
            "vendor_category": "Consulting & Advisory",
            "description": "Financial and compliance advisory services.",
            "gstin": "07AABFM5512R1Z2",
            "pan": "AABFM5512R",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "Mehta Advisory LLP",
            "bank_name": "ICICI Bank",
            "account_number": "001105044321",
            "ifsc_code": "ICIC0000104",
            "account_type": "Current Account",
            "docs": {
                "pan_document": "data/sample_docs/mehta_pan.pdf",
                "bank_proof": "data/sample_docs/mehta_bank.pdf",
            },
        },
        "Bank Account Name Mismatch (Expected: PENDING)": {
            "legal_name": "Nova Logistics Pvt Ltd",
            "trade_name": "Nova Freight",
            "business_type": "Private Limited (Pvt Ltd)",
            "country": "India",
            "address": "Plot 12, Andheri East",
            "city": "Mumbai",
            "state": "Maharashtra",
            "postal_code": "400069",
            "website": "https://novalogistics.in",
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
            "docs": {
                "gst_certificate": "data/sample_docs/nova_gst.pdf",
                "pan_document": "data/sample_docs/nova_pan.pdf",
                "bank_proof": "data/sample_docs/nova_bank_mismatch.pdf",
                "incorporation_cert": "data/sample_docs/nova_incorp.pdf",
                "address_proof": "data/sample_docs/nova_gst.pdf",
            },
        },
        "Duplicate Active Vendor GSTIN (Expected: REJECTED)": {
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
            "description": "Duplicate registration attempt for an already approved vendor.",
            "gstin": "29AABCI9921K1Z3",
            "pan": "AABCI9921K",
            "tax_status": "Registered",
            "tax_country": "India",
            "account_holder_name": "Infosense Technologies Pvt Ltd",
            "bank_name": "HDFC Bank",
            "account_number": "50200011225512",
            "ifsc_code": "HDFC0000060",
            "account_type": "Current Account",
            "docs": {
                "gst_certificate": "data/sample_docs/technova_gst.pdf",
                "pan_document": "data/sample_docs/technova_pan.pdf",
                "bank_proof": "data/sample_docs/technova_bank.pdf",
                "incorporation_cert": "data/sample_docs/technova_incorp.pdf",
            },
        },
    }

    with open(os.path.join(DATA_DIR, "sample_vendors.json"), "w", encoding="utf-8") as f:
        json.dump(scenarios, f, indent=2)

    print("Synthetic sample documents and sample_vendors.json generated successfully.")


if __name__ == "__main__":
    main()
