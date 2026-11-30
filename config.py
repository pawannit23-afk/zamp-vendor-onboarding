"""
Global configuration, business rule defaults, and secure credential lookup for VendorFlow AI.
"""

from __future__ import annotations

import os
from typing import Dict, List

APP_NAME = "VendorFlow AI"
APP_SUBTITLE = "Intelligent Vendor Management"
APP_VERSION = "2.0.0"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
SAMPLE_DOCS_DIR = os.path.join(DATA_DIR, "sample_docs")
DB_PATH = os.path.join(DATA_DIR, "vendorflow.db")

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB per file
ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}

GEMINI_MODEL_NAME = "gemini-2.5-flash"
GEMINI_TIMEOUT_SECONDS = 20
GROQ_TEXT_MODEL = "openai/gpt-oss-120b"
GROQ_VISION_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"
GROQ_FALLBACK_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "llama-3.3-70b-versatile",
]


SUPPORTED_COUNTRIES: List[str] = [
    "India",
    "United States",
    "United Kingdom",
    "Singapore",
    "United Arab Emirates",
]

BUSINESS_TYPES: List[str] = [
    "Private Limited (Pvt Ltd)",
    "Limited Liability Partnership (LLP)",
    "Public Limited",
    "Sole Proprietorship",
    "Partnership Firm",
    "LLC / Corporation",
]

VENDOR_CATEGORIES: List[str] = [
    "IT & Cloud Services",
    "Logistics & Freight",
    "Consulting & Advisory",
    "Manufacturing & Supply",
    "Marketing & Media",
    "Facilities & Operations",
]

ACCOUNT_TYPES: List[str] = [
    "Current Account",
    "Savings Account",
    "Corporate Checking",
]

DOCUMENT_CATEGORIES: List[str] = [
    "GST Certificate",
    "PAN Document",
    "Bank Proof",
    "Certificate of Incorporation",
    "Address Proof",
    "MSME Certificate",
    "Other",
    "Unrecognized Document",
]

# Required document keys mapped to human-friendly labels
DOCUMENT_SLOTS: Dict[str, Dict[str, str]] = {
    "gst_certificate": {
        "label": "GST Registration Certificate",
        "classifier_type": "GST Certificate",
        "helper": "Upload Form GST REG-06 or official tax registration certificate (PDF, PNG, JPG).",
    },
    "pan_document": {
        "label": "PAN Document",
        "classifier_type": "PAN Document",
        "helper": "Upload corporate or proprietor PAN card (PDF, PNG, JPG).",
    },
    "bank_proof": {
        "label": "Cancelled Cheque / Bank Proof",
        "classifier_type": "Bank Proof",
        "helper": "Upload a cancelled cheque leaf or bank-stamped account letter showing IFSC & account name.",
    },
    "incorporation_cert": {
        "label": "Certificate of Incorporation",
        "classifier_type": "Certificate of Incorporation",
        "helper": "Upload MCA Certificate of Incorporation, Partnership Deed, or Business License.",
    },
    "address_proof": {
        "label": "Registered Address Proof",
        "classifier_type": "Address Proof",
        "helper": "Upload utility bill, lease agreement, or official address proof.",
    },
    "msme_certificate": {
        "label": "MSME / Udyam Certificate (Optional)",
        "classifier_type": "MSME Certificate",
        "helper": "Optional: Upload Udyam Registration for 45-day MSME payment priority.",
    },
    "other_compliance": {
        "label": "Other Compliance Document (Optional)",
        "classifier_type": "Other",
        "helper": "Optional: Insurance certificate, ISO/SOC2 report, or vendor declaration.",
    },
}

# Indian GST 2-digit State Codes
INDIAN_GST_STATE_CODES: Dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "24": "Gujarat",
    "27": "Maharashtra",
    "29": "Karnataka",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "36": "Telangana",
    "37": "Andhra Pradesh",
}

DEFAULT_REQUIRED_DOCS_BY_COUNTRY: Dict[str, List[str]] = {
    "India": ["gst_certificate", "pan_document", "bank_proof", "incorporation_cert"],
    "United States": ["gst_certificate", "bank_proof", "incorporation_cert"],
    "United Kingdom": ["gst_certificate", "bank_proof", "incorporation_cert"],
    "Singapore": ["gst_certificate", "bank_proof", "incorporation_cert"],
    "United Arab Emirates": ["gst_certificate", "bank_proof", "incorporation_cert"],
}

DEFAULT_SETTINGS: Dict[str, object] = {
    "company_name": "Acme Enterprise Procurement",
    "supported_countries": SUPPORTED_COUNTRIES,
    "vendor_categories": VENDOR_CATEGORIES,
    "required_docs_india": ["gst_certificate", "pan_document", "bank_proof"],
    "strict_duplicate_rejection": True,
    "require_incorporation_for_corp": False,
}


def get_gemini_api_key() -> str:
    """
    Resolves Gemini API key from environment variables, database, Streamlit secrets, or runtime session state.
    Never exposes or logs the key. Ignores any Groq key (gsk_...) mistakenly saved as Gemini.
    """
    def _clean(val: str) -> str:
        s = str(val or "").strip()
        return "" if s.startswith("gsk_") else s

    # 1. Environment variable
    env_key = _clean(os.getenv("GEMINI_API_KEY", ""))
    if env_key:
        return env_key

    # 2. Streamlit secrets
    try:
        import streamlit as st
        if "GEMINI_API_KEY" in st.secrets:
            sec_key = _clean(str(st.secrets["GEMINI_API_KEY"]))
            if sec_key:
                return sec_key
    except Exception:
        pass

    # 3. Database persisted setting
    try:
        from database import get_setting
        db_key = _clean(str(get_setting("gemini_api_key", "")))
        if db_key:
            return db_key
    except Exception:
        pass

    # 4. Streamlit session state
    try:
        import streamlit as st
        session_key = _clean(str(st.session_state.get("runtime_gemini_api_key", "")))
        if session_key:
            return session_key

        widget_key = _clean(str(st.session_state.get("set_runtime_key", "")))
        if widget_key:
            return widget_key
    except Exception:
        pass

    return ""


def get_groq_api_key() -> str:
    """
    Resolves free-tier Groq API key from environment variables, database, Streamlit secrets, or runtime session state.
    Never exposes or logs the key.
    """
    # 1. Environment variable
    env_key = os.getenv("GROQ_API_KEY", "").strip()
    if env_key:
        return env_key

    # 2. Streamlit secrets
    try:
        import streamlit as st
        if "GROQ_API_KEY" in st.secrets:
            sec_key = str(st.secrets["GROQ_API_KEY"]).strip()
            if sec_key:
                return sec_key
    except Exception:
        pass

    # 3. Database persisted setting
    try:
        from database import get_setting
        db_key = str(get_setting("groq_api_key", "")).strip()
        if db_key:
            return db_key
        # Check if accidentally saved in gemini_api_key slot
        gem_db = str(get_setting("gemini_api_key", "")).strip()
        if gem_db.startswith("gsk_"):
            return gem_db
    except Exception:
        pass

    # 4. Streamlit session state
    try:
        import streamlit as st
        session_key = str(st.session_state.get("runtime_groq_api_key", "")).strip()
        if session_key:
            return session_key

        widget_key = str(st.session_state.get("set_runtime_groq_key", "")).strip()
        if widget_key:
            return widget_key

        # Check if accidentally set in gemini session slot
        gem_sess = str(st.session_state.get("runtime_gemini_api_key", "")).strip()
        if gem_sess.startswith("gsk_"):
            return gem_sess
    except Exception:
        pass

    return ""



