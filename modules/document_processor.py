"""
Document processing module for VendorFlow AI.
Handles safe file validation, size enforcement, secure local storage,
PDF text extraction via pypdf, and image integrity verification.
"""

from __future__ import annotations

import io
import os
import re
from typing import Any, Dict, Tuple

from PIL import Image
from pypdf import PdfReader

from config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_BYTES, UPLOAD_DIR


def sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename or "document")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned or "document.bin"


def validate_uploaded_file(filename: str, file_bytes: bytes) -> Tuple[bool, str]:
    """Validates file extension, non-empty content, and maximum file size limit."""
    if not filename:
        return False, "Missing filename."
    ext = os.path.splitext(filename)[1].lower().lstrip(".")
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"Unsupported file format '.{ext}'. Allowed formats: PDF, PNG, JPG."
    if not file_bytes:
        return False, "Uploaded file is empty (0 bytes)."
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        mb = round(len(file_bytes) / (1024 * 1024), 2)
        return False, f"File size ({mb} MB) exceeds the 10 MB limit."
    return True, "Valid file."


def save_uploaded_file(application_id: str, slot_key: str, filename: str, file_bytes: bytes) -> str:
    """Safely stores an uploaded file inside data/uploads/<application_id>/."""
    safe_app = re.sub(r"[^A-Za-z0-9_-]", "", application_id) or "APP_UNKNOWN"
    safe_name = sanitize_filename(filename)
    target_dir = os.path.join(UPLOAD_DIR, safe_app)
    os.makedirs(target_dir, exist_ok=True)
    target_path = os.path.join(target_dir, f"{slot_key}_{safe_name}")
    with open(target_path, "wb") as f:
        f.write(file_bytes)
    return target_path


def extract_document_content(filename: str, file_bytes: bytes) -> Tuple[bool, str, str]:
    """
    Extracts readable text from PDFs or verifies image readability.
    Returns (is_readable, extracted_text, note).
    """
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")

    if ext == "pdf":
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            if len(reader.pages) == 0:
                return False, "", "This PDF has zero pages and cannot be read."
            chunks = []
            for page in reader.pages:
                chunks.append(page.extract_text() or "")
            text = "\n".join(chunks).strip()
            if not text:
                return (
                    False,
                    "",
                    "We could not read selectable text from this PDF (it may be a scanned image or blank).",
                )
            return True, text, f"Extracted {len(text)} characters across {len(reader.pages)} page(s)."
        except Exception as exc:
            return False, "", f"We could not read this PDF file because it appears corrupted ({type(exc).__name__})."

    if ext in ("png", "jpg", "jpeg"):
        try:
            with Image.open(io.BytesIO(file_bytes)) as img:
                img.verify()
            return True, "", "Image verified and ready for visual inspection."
        except Exception as exc:
            return False, "", f"We could not open this image file ({type(exc).__name__})."

    return False, "", "Unsupported file type."


def process_document_upload(
    application_id: str,
    slot_key: str,
    filename: str,
    file_bytes: bytes,
) -> Dict[str, Any]:
    """Validates, stores, and extracts content for a single uploaded document."""
    ok, msg = validate_uploaded_file(filename, file_bytes)
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")

    if not ok:
        return {
            "slot_key": slot_key,
            "file_name": sanitize_filename(filename),
            "file_type": ext.upper() or "UNKNOWN",
            "file_size_bytes": len(file_bytes or b""),
            "storage_path": "",
            "upload_status": "Invalid",
            "classified_type": "Unrecognized Document",
            "extraction_status": "Failed",
            "review_status": "Requires Review",
            "extracted_text": "",
            "is_readable": False,
            "note": msg,
        }

    storage_path = save_uploaded_file(application_id, slot_key, filename, file_bytes)
    is_readable, text, note = extract_document_content(filename, file_bytes)

    return {
        "slot_key": slot_key,
        "file_name": sanitize_filename(filename),
        "file_type": ext.upper(),
        "file_size_bytes": len(file_bytes),
        "storage_path": storage_path,
        "upload_status": "Uploaded",
        "classified_type": "Unrecognized Document",
        "extraction_status": "Extracted" if (is_readable and text) else ("Image Ready" if is_readable else "Unreadable"),
        "review_status": "Pending Review" if is_readable else "Manual Review Required",
        "extracted_text": text,
        "is_readable": is_readable,
        "note": note,
    }
