"""
Document Classification & Completeness Module (Step 3).
Classifies uploaded documents into the 8 standard categories and generates
the procurement Document Checklist.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import DOCUMENT_CATEGORIES, DOCUMENT_SLOTS
from modules.vendor_registration import get_required_document_slots

CANONICAL_DOCUMENT_TYPES: Dict[str, Dict[str, Any]] = {
    "GST_CERTIFICATE": {
        "label": "GST Certificate",
        "slot_key": "gst_certificate",
        "aliases": {
            "gst_certificate",
            "gst certificate",
            "gst registration certificate",
            "gst reg-06",
            "gstin certificate",
        },
    },
    "PAN_DOCUMENT": {
        "label": "PAN Document",
        "slot_key": "pan_document",
        "aliases": {
            "pan_document",
            "pan document",
            "pan card",
            "pan",
        },
    },
    "BANK_PROOF": {
        "label": "Bank Proof",
        "slot_key": "bank_proof",
        "aliases": {
            "bank_proof",
            "bank proof",
            "cancelled cheque / bank proof",
            "cancelled cheque",
            "bank statement",
        },
    },
    "CERTIFICATE_OF_INCORPORATION": {
        "label": "Certificate of Incorporation",
        "slot_key": "incorporation_cert",
        "aliases": {
            "certificate_of_incorporation",
            "certificate of incorporation",
            "incorporation_cert",
            "coi",
            "mca certificate",
        },
    },
    "ADDRESS_PROOF": {
        "label": "Address Proof",
        "slot_key": "address_proof",
        "aliases": {
            "address_proof",
            "address proof",
            "registered address proof",
        },
    },
    "MSME_CERTIFICATE": {
        "label": "MSME Certificate",
        "slot_key": "msme_certificate",
        "aliases": {
            "msme_certificate",
            "msme certificate",
            "msme / udyam certificate",
            "msme / udyam certificate (optional)",
            "udyam certificate",
        },
    },
    "OTHER_COMPLIANCE": {
        "label": "Other",
        "slot_key": "other_compliance",
        "aliases": {
            "other_compliance",
            "other",
            "other compliance document",
            "other compliance document (optional)",
        },
    },
    "UNRECOGNIZED": {
        "label": "Unrecognized Document",
        "slot_key": "",
        "aliases": {
            "unrecognized",
            "unrecognized document",
            "unknown",
        },
    },
}

_ALIAS_TO_CANONICAL: Dict[str, str] = {}
for _cid, _meta in CANONICAL_DOCUMENT_TYPES.items():
    _ALIAS_TO_CANONICAL[_cid.lower()] = _cid
    _ALIAS_TO_CANONICAL[_meta["label"].lower()] = _cid
    if _meta["slot_key"]:
        _ALIAS_TO_CANONICAL[_meta["slot_key"].lower()] = _cid
    for _alias in _meta["aliases"]:
        _ALIAS_TO_CANONICAL[_alias.lower()] = _cid


def normalize_document_type_id(value: Optional[str]) -> str:
    """Maps any document type label, alias, slot_key, or canonical ID to its canonical document_type_id."""
    raw = str(value or "").strip().lower()
    if not raw:
        return "UNRECOGNIZED"
    if raw in _ALIAS_TO_CANONICAL:
        return _ALIAS_TO_CANONICAL[raw]
    # Substring fallback for slightly varied labels
    if "gst" in raw:
        return "GST_CERTIFICATE"
    if "pan" in raw:
        return "PAN_DOCUMENT"
    if "bank" in raw or "cheque" in raw:
        return "BANK_PROOF"
    if "incorporation" in raw or "coi" in raw:
        return "CERTIFICATE_OF_INCORPORATION"
    if "address" in raw:
        return "ADDRESS_PROOF"
    if "msme" in raw or "udyam" in raw:
        return "MSME_CERTIFICATE"
    if "other" in raw:
        return "OTHER_COMPLIANCE"
    return "UNRECOGNIZED"


def canonical_to_label(doc_type_id: str) -> str:
    """Returns the standard DOCUMENT_CATEGORIES human-readable label for a canonical document_type_id."""
    cid = normalize_document_type_id(doc_type_id)
    return CANONICAL_DOCUMENT_TYPES.get(cid, CANONICAL_DOCUMENT_TYPES["UNRECOGNIZED"])["label"]


def canonical_to_slot_key(doc_type_id: str) -> str:
    """Returns the DOCUMENT_SLOTS key for a canonical document_type_id, or empty string if unrecognized."""
    cid = normalize_document_type_id(doc_type_id)
    return CANONICAL_DOCUMENT_TYPES.get(cid, {}).get("slot_key", "")


def get_doc_type_id(doc: Dict[str, Any]) -> str:
    """Resolves the canonical document_type_id for a document dict across legacy and new fields."""
    explicit_id = str(doc.get("document_type_id") or "").strip()
    if explicit_id:
        cid = normalize_document_type_id(explicit_id)
        if cid != "UNRECOGNIZED":
            return cid

    for key in ("classified_type", "document_type"):
        val = str(doc.get(key) or "").strip()
        if val:
            cid = normalize_document_type_id(val)
            if cid != "UNRECOGNIZED":
                return cid
            if val == "Unrecognized Document":
                return "UNRECOGNIZED"

    slot_key = str(doc.get("slot_key") or "").strip()
    if slot_key:
        return normalize_document_type_id(slot_key)
    return "UNRECOGNIZED"


def classify_single_document(
    doc: Dict[str, Any],
    gemini_classifications: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Classifies an uploaded document into one of the 8 allowed categories.
    Unreadable documents are marked as 'Unrecognized Document'.
    """
    if not doc.get("is_readable", True):
        return "Unrecognized Document"

    fname = str(doc.get("file_name", "")).lower()
    native_text = str(doc.get("extracted_text", "") or "")
    ocr_text = str(doc.get("ocr_text", "") or "")
    text = f"{native_text}\n{ocr_text}".strip().lower()

    # Deterministic content-based classification
    if "gst reg-06" in text or "gstin" in text or "goods and services tax" in text:
        return "GST Certificate"
    if "permanent account number" in text or "income tax department" in text:
        return "PAN Document"
    if "ifsc" in text or "cancelled cheque" in text or "account holder" in text or ("bank" in text and "account" in text):
        return "Bank Proof"
    if "certificate of incorporation" in text or "ministry of corporate affairs" in text or "cin:" in text or "corporate identity number" in text:
        return "Certificate of Incorporation"
    if "udyam" in text or "msme" in text or "micro, small" in text:
        return "MSME Certificate"
    if "utility bill" in text or "lease agreement" in text or "address proof" in text:
        return "Address Proof"

    # Check Gemini classification if available
    if gemini_classifications:
        for item in gemini_classifications:
            if item.get("file_name", "").lower() == fname:
                candidate = item.get("document_type", "")
                if candidate in DOCUMENT_CATEGORIES:
                    return candidate
                cid = normalize_document_type_id(candidate)
                if cid != "UNRECOGNIZED":
                    return canonical_to_label(cid)

    # Fallback to filename/slot hints for image files where OCR wasn't run
    if doc.get("file_type", "").upper() in ("PNG", "JPG", "JPEG"):
        slot_key = doc.get("slot_key", "")
        if slot_key in DOCUMENT_SLOTS:
            return DOCUMENT_SLOTS[slot_key]["classifier_type"]

    if "gst" in fname:
        return "GST Certificate"
    if "pan" in fname:
        return "PAN Document"
    if "cheque" in fname or "bank" in fname:
        return "Bank Proof"
    if "incorp" in fname or "mca" in fname or "coi" in fname:
        return "Certificate of Incorporation"
    if "msme" in fname or "udyam" in fname:
        return "MSME Certificate"
    if "address" in fname:
        return "Address Proof"

    return "Unrecognized Document"


def classify_and_build_checklist(
    uploaded_docs: List[Dict[str, Any]],
    country: str = "India",
    vendor_category: str = "",
    gemini_classifications: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Classifies all uploaded documents and produces a complete Document Checklist
    comparing uploaded files against required document slots.
    """
    required_slots = get_required_document_slots(country=country, vendor_category=vendor_category)
    docs_by_slot: Dict[str, Dict[str, Any]] = {}

    for doc in uploaded_docs:
        classified = classify_single_document(doc, gemini_classifications)
        doc["classified_type"] = classified
        doc["document_type_id"] = normalize_document_type_id(classified)
        if classified == "Unrecognized Document" or not doc.get("is_readable", True):
            doc["review_status"] = "Manual Review Required"
        else:
            doc["review_status"] = "Classified"
        slot_key = doc.get("slot_key") or canonical_to_slot_key(doc["document_type_id"]) or "other_compliance"
        docs_by_slot[slot_key] = doc

    checklist: List[Dict[str, Any]] = []
    missing_mandatory: List[str] = []
    unrecognized_docs: List[str] = []

    for slot_key, meta in DOCUMENT_SLOTS.items():
        is_required = slot_key in required_slots
        doc = docs_by_slot.get(slot_key)
        slot_doc_type_id = normalize_document_type_id(slot_key)
        if doc:
            if doc["classified_type"] == "Unrecognized Document" or not doc.get("is_readable", True):
                unrecognized_docs.append(doc["file_name"])
            checklist.append(
                {
                    "slot_key": slot_key,
                    "document_type_id": slot_doc_type_id,
                    "document_name": meta["label"],
                    "requirement": "Required" if is_required else "Optional",
                    "upload_status": doc.get("upload_status", "Uploaded"),
                    "file_name": doc.get("file_name", ""),
                    "classification_status": doc.get("classified_type", "Unrecognized Document"),
                    "extraction_status": doc.get("extraction_status", "Pending"),
                    "review_status": doc.get("review_status", "Pending Review"),
                }
            )
        else:
            if is_required:
                missing_mandatory.append(meta["label"])
            checklist.append(
                {
                    "slot_key": slot_key,
                    "document_type_id": slot_doc_type_id,
                    "document_name": meta["label"],
                    "requirement": "Required" if is_required else "Optional",
                    "upload_status": "Missing" if is_required else "Not Provided",
                    "file_name": "-",
                    "classification_status": "-",
                    "extraction_status": "-",
                    "review_status": "Missing Required Document" if is_required else "Optional",
                }
            )

    return {
        "checklist": checklist,
        "missing_mandatory": missing_mandatory,
        "unrecognized_docs": unrecognized_docs,
        "required_slots": required_slots,
    }
