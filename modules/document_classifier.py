"""
Document Classification & Completeness Module (Step 3).
Classifies uploaded documents into the 8 standard categories and generates
the procurement Document Checklist.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import DOCUMENT_CATEGORIES, DOCUMENT_SLOTS
from modules.vendor_registration import get_required_document_slots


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
    text = str(doc.get("extracted_text", "")).lower()

    # Deterministic content-based classification
    if "gst reg-06" in text or "gstin" in text or "goods and services tax" in text:
        return "GST Certificate"
    if "permanent account number" in text or "income tax department" in text:
        return "PAN Document"
    if "ifsc" in text or "cancelled cheque" in text or "account holder" in text or "bank" in text and "account" in text:
        return "Bank Proof"
    if "certificate of incorporation" in text or "ministry of corporate affairs" in text or "cin:" in text:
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
    if "incorp" in fname or "mca" in fname:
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
        if classified == "Unrecognized Document" or not doc.get("is_readable", True):
            doc["review_status"] = "Manual Review Required"
        else:
            doc["review_status"] = "Classified"
        docs_by_slot[doc.get("slot_key", "other_compliance")] = doc

    checklist: List[Dict[str, Any]] = []
    missing_mandatory: List[str] = []
    unrecognized_docs: List[str] = []

    for slot_key, meta in DOCUMENT_SLOTS.items():
        is_required = slot_key in required_slots
        doc = docs_by_slot.get(slot_key)
        if doc:
            if doc["classified_type"] == "Unrecognized Document" or not doc.get("is_readable", True):
                unrecognized_docs.append(doc["file_name"])
            checklist.append(
                {
                    "slot_key": slot_key,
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
