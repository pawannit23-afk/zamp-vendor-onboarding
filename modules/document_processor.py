"""
Document processing module for VendorFlow AI.
Handles safe file validation, size enforcement, secure local storage,
hybrid PDF text extraction (pypdf + PyMuPDF + RapidOCR on every page),
image preprocessing + RapidOCR, and structured extraction diagnostics.
"""

from __future__ import annotations

import io
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageEnhance, ImageOps
from pypdf import PdfReader

from config import (
    ALLOWED_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    OCR_DEBUG,
    OCR_DPI,
    OCR_ENABLED,
    OCR_LANGUAGE,
    OCR_MAX_PAGES,
    UPLOAD_DIR,
)

logger = logging.getLogger(__name__)
if OCR_DEBUG:
    logger.setLevel(logging.DEBUG)

_OCR_ENGINE_CACHE: Optional[Any] = None
_OCR_ENGINE_INIT_ATTEMPTED: bool = False
_OCR_ENGINE_DIAGNOSTICS: Dict[str, Any] = {
    "available": False,
    "engine": "uninitialized",
    "error_category": None,
    "error_message": "",
    "language": OCR_LANGUAGE,
}


def get_ocr_engine_diagnostics() -> Dict[str, Any]:
    """Returns a copy of the current RapidOCR initialization diagnostics."""
    return dict(_OCR_ENGINE_DIAGNOSTICS)


def _get_ocr_engine() -> Tuple[Optional[Any], Dict[str, Any]]:
    """
    Lazy-loads and caches RapidOCR once per process with explicit diagnostics.
    Distinguishes disabled state, missing dependency, and initialization errors.
    Never logs sensitive document content.
    """
    global _OCR_ENGINE_CACHE, _OCR_ENGINE_INIT_ATTEMPTED, _OCR_ENGINE_DIAGNOSTICS

    if not OCR_ENABLED:
        _OCR_ENGINE_DIAGNOSTICS = {
            "available": False,
            "engine": "disabled",
            "error_category": "disabled_by_config",
            "error_message": "OCR is disabled via OCR_ENABLED=False.",
            "language": OCR_LANGUAGE,
        }
        return None, get_ocr_engine_diagnostics()

    if _OCR_ENGINE_INIT_ATTEMPTED:
        return _OCR_ENGINE_CACHE, get_ocr_engine_diagnostics()

    _OCR_ENGINE_INIT_ATTEMPTED = True
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        msg = f"Missing OCR dependency 'rapidocr-onnxruntime': {exc}"
        logger.error(msg)
        _OCR_ENGINE_CACHE = None
        _OCR_ENGINE_DIAGNOSTICS = {
            "available": False,
            "engine": "unavailable",
            "error_category": "missing_dependency",
            "error_message": msg,
            "language": OCR_LANGUAGE,
        }
        return None, get_ocr_engine_diagnostics()

    try:
        _OCR_ENGINE_CACHE = RapidOCR()
        _OCR_ENGINE_DIAGNOSTICS = {
            "available": True,
            "engine": "rapidocr_onnxruntime",
            "error_category": None,
            "error_message": "",
            "language": OCR_LANGUAGE,
        }
        if OCR_DEBUG:
            logger.debug("RapidOCR initialized successfully (language=%s, dpi=%s).", OCR_LANGUAGE, OCR_DPI)
    except Exception as exc:
        msg = f"RapidOCR initialization failed ({type(exc).__name__}): {exc}"
        logger.error(msg)
        _OCR_ENGINE_CACHE = None
        _OCR_ENGINE_DIAGNOSTICS = {
            "available": False,
            "engine": "unavailable",
            "error_category": "init_error",
            "error_message": msg,
            "language": OCR_LANGUAGE,
        }

    return _OCR_ENGINE_CACHE, get_ocr_engine_diagnostics()


def preprocess_image_for_ocr(image_bytes: bytes) -> Tuple[bytes, Optional[str]]:
    """
    Safely preprocesses an image for OCR without damaging text:
    - Applies EXIF orientation / rotation correction
    - Composites alpha onto white background and converts RGB -> grayscale
    - Upscales small images (min side < 1000px) with LANCZOS
    - Applies mild contrast and sharpness enhancement
    Returns (png_bytes, error_message_or_none).
    """
    try:
        with Image.open(io.BytesIO(image_bytes)) as raw_img:
            img = ImageOps.exif_transpose(raw_img)
            if img.mode in ("RGBA", "LA", "PA"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                alpha = img.convert("RGBA").split()[-1]
                bg.paste(img.convert("RGB"), mask=alpha)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            width, height = img.size
            min_side = min(width, height)
            if min_side > 0 and min_side < 1000:
                scale = min(2.5, 1200.0 / float(min_side))
                new_size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
                img = img.resize(new_size, Image.Resampling.LANCZOS)

            gray = img.convert("L")
            gray = ImageEnhance.Contrast(gray).enhance(1.25)
            gray = ImageEnhance.Sharpness(gray).enhance(1.3)

            out = io.BytesIO()
            gray.save(out, format="PNG")
            return out.getvalue(), None
    except Exception as exc:
        return b"", f"Image preprocessing failed ({type(exc).__name__}): {exc}"


def _run_ocr_on_image_bytes(image_bytes: bytes, preprocess: bool = True) -> Tuple[str, Optional[str]]:
    """
    Runs offline RapidOCR on PNG/JPG bytes.
    Returns (extracted_text, error_message_or_none). Never logs document text.
    """
    if not image_bytes:
        return "", "OCR input image bytes are empty."

    engine, diag = _get_ocr_engine()
    if engine is None:
        return "", diag.get("error_message") or "OCR engine is unavailable."

    payload_bytes = image_bytes
    if preprocess:
        processed, prep_err = preprocess_image_for_ocr(image_bytes)
        if prep_err:
            return "", prep_err
        payload_bytes = processed

    try:
        result, _ = engine(payload_bytes)
        if not result:
            return "", None
        lines = [
            str(item[1]).strip()
            for item in result
            if isinstance(item, (list, tuple)) and len(item) >= 2 and str(item[1]).strip()
        ]
        return "\n".join(lines).strip(), None
    except Exception as exc:
        msg = f"OCR execution failed ({type(exc).__name__}): {exc}"
        logger.warning(msg)
        return "", msg


def _normalize_line_for_dedup(line: str) -> str:
    return re.sub(r"\s+", " ", line or "").strip().lower()


def _deduplicate_ocr_lines(native_text: str, ocr_text: str) -> str:
    """
    Removes obvious repeated lines from OCR output that already appear verbatim
    (modulo whitespace/case) in native text on the same page, or consecutive
    duplicates in OCR output, without deleting meaningful unique content.
    """
    if not ocr_text:
        return ""

    native_lines = {
        _normalize_line_for_dedup(ln)
        for ln in (native_text or "").splitlines()
        if _normalize_line_for_dedup(ln)
    }

    kept: List[str] = []
    seen_ocr: set[str] = set()
    for raw_line in ocr_text.splitlines():
        cleaned = raw_line.strip()
        if not cleaned:
            continue
        norm = _normalize_line_for_dedup(cleaned)
        if not norm:
            continue
        if norm in native_lines:
            continue
        if norm in seen_ocr and len(norm) > 3:
            continue
        seen_ocr.add(norm)
        kept.append(cleaned)

    return "\n".join(kept).strip()


def _open_pymupdf_doc(file_bytes: bytes) -> Tuple[Optional[Any], Optional[str]]:
    """Imports PyMuPDF and opens PDF bytes, distinguishing missing dependency vs render open error."""
    try:
        import pymupdf  # preferred modern import
    except ImportError:
        try:
            import fitz as pymupdf  # fallback alias
        except ImportError as exc:
            msg = f"Missing PDF rendering dependency 'pymupdf': {exc}"
            logger.error(msg)
            return None, msg

    try:
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
        return doc, None
    except Exception as exc:
        msg = f"PDF render open failed ({type(exc).__name__}): {exc}"
        logger.warning(msg)
        return None, msg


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


def _extract_pdf_detailed(file_bytes: bytes) -> Dict[str, Any]:
    """
    Extracts native text via pypdf AND runs RapidOCR via PyMuPDF on EVERY page
    up to OCR_MAX_PAGES (never skipping OCR based on native text length).
    """
    ts = datetime.now(timezone.utc).isoformat()
    errors: List[str] = []

    try:
        reader = PdfReader(io.BytesIO(file_bytes))
    except Exception as exc:
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": f"We could not read this PDF file because it appears corrupted ({type(exc).__name__}).",
            "total_pages": 0,
            "processed_pages": 0,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 0,
            "ocr_engine": get_ocr_engine_diagnostics().get("engine", "unavailable"),
            "extraction_errors": [f"PDF parse error ({type(exc).__name__}): {exc}"],
            "extraction_timestamp": ts,
        }

    total_pages = len(reader.pages)
    if total_pages == 0:
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": "This PDF has zero pages and cannot be read.",
            "total_pages": 0,
            "processed_pages": 0,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 0,
            "ocr_engine": get_ocr_engine_diagnostics().get("engine", "unavailable"),
            "extraction_errors": ["PDF contains 0 pages."],
            "extraction_timestamp": ts,
        }

    pages_to_process = min(total_pages, OCR_MAX_PAGES)
    if total_pages > OCR_MAX_PAGES:
        errors.append(f"Document has {total_pages} pages; processed first {OCR_MAX_PAGES} pages (OCR_MAX_PAGES).")

    fitz_doc = None
    ocr_engine_name = "disabled"
    if OCR_ENABLED:
        _, ocr_diag = _get_ocr_engine()
        ocr_engine_name = str(ocr_diag.get("engine", "unavailable"))
        if not ocr_diag.get("available"):
            errors.append(ocr_diag.get("error_message") or "OCR engine unavailable.")
        fitz_doc, render_open_err = _open_pymupdf_doc(file_bytes)
        if render_open_err:
            errors.append(render_open_err)

    page_sections: List[str] = []
    native_total_len = 0
    ocr_total_len = 0
    pages_requiring_ocr = 0
    page_failures = 0

    try:
        for idx in range(pages_to_process):
            page_num = idx + 1
            native_text = ""
            try:
                native_text = (reader.pages[idx].extract_text() or "").strip()
            except Exception as exc:
                page_failures += 1
                errors.append(f"Page {page_num} native extraction error ({type(exc).__name__}): {exc}")

            if native_text:
                native_total_len += len(native_text)
                page_sections.append(f"[Page {page_num} | Native]\n{native_text}")

            if len(native_text) < 40:
                pages_requiring_ocr += 1

            # Run OCR on EVERY rendered page when OCR_ENABLED, even if native text exists
            if OCR_ENABLED and fitz_doc is not None and idx < len(fitz_doc):
                try:
                    pix = fitz_doc[idx].get_pixmap(dpi=OCR_DPI)
                    raw_ocr_text, ocr_err = _run_ocr_on_image_bytes(pix.tobytes("png"), preprocess=True)
                    if ocr_err:
                        page_failures += 1
                        errors.append(f"Page {page_num} OCR error: {ocr_err}")
                    elif raw_ocr_text:
                        deduped_ocr = _deduplicate_ocr_lines(native_text, raw_ocr_text)
                        if deduped_ocr:
                            ocr_total_len += len(deduped_ocr)
                            page_sections.append(f"[Page {page_num} | OCR]\n{deduped_ocr}")
                except Exception as exc:
                    page_failures += 1
                    errors.append(f"Page {page_num} PDF render/OCR error ({type(exc).__name__}): {exc}")
    finally:
        if fitz_doc is not None:
            try:
                fitz_doc.close()
            except Exception:
                pass

    combined_text = "\n\n".join(page_sections).strip()
    if not combined_text:
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": "No readable native or OCR text could be extracted from this PDF.",
            "total_pages": total_pages,
            "processed_pages": pages_to_process,
            "native_text_len": native_total_len,
            "ocr_text_len": ocr_total_len,
            "pages_requiring_ocr": pages_requiring_ocr,
            "ocr_engine": ocr_engine_name,
            "extraction_errors": errors or ["Empty text after native and OCR extraction."],
            "extraction_timestamp": ts,
        }

    if total_pages > OCR_MAX_PAGES or page_failures > 0:
        status = "PARTIALLY_EXTRACTED"
    elif native_total_len > 0 and ocr_total_len > 0:
        status = "HYBRID_EXTRACTED"
    elif native_total_len > 0:
        status = "NATIVE_EXTRACTED"
    else:
        status = "OCR_EXTRACTED"

    note = (
        f"{status}: processed {pages_to_process}/{total_pages} page(s) "
        f"(native={native_total_len} chars, ocr={ocr_total_len} chars)."
    )
    if OCR_DEBUG:
        logger.debug("PDF extraction completed: status=%s pages=%s/%s errors=%d", status, pages_to_process, total_pages, len(errors))

    return {
        "is_readable": True,
        "extracted_text": combined_text,
        "extraction_status": status,
        "note": note,
        "total_pages": total_pages,
        "processed_pages": pages_to_process,
        "native_text_len": native_total_len,
        "ocr_text_len": ocr_total_len,
        "pages_requiring_ocr": pages_requiring_ocr,
        "ocr_engine": ocr_engine_name,
        "extraction_errors": errors,
        "extraction_timestamp": ts,
    }


def _extract_image_detailed(file_bytes: bytes) -> Dict[str, Any]:
    """Verifies image integrity, preprocesses safely, and runs RapidOCR."""
    ts = datetime.now(timezone.utc).isoformat()
    errors: List[str] = []

    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            img.verify()
    except Exception as exc:
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": f"We could not open this image file ({type(exc).__name__}).",
            "total_pages": 0,
            "processed_pages": 0,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 0,
            "ocr_engine": get_ocr_engine_diagnostics().get("engine", "unavailable"),
            "extraction_errors": [f"Image verification failed ({type(exc).__name__}): {exc}"],
            "extraction_timestamp": ts,
        }

    _, ocr_diag = _get_ocr_engine()
    ocr_engine_name = str(ocr_diag.get("engine", "disabled" if not OCR_ENABLED else "unavailable"))

    if not OCR_ENABLED:
        errors.append("OCR is disabled via OCR_ENABLED=False.")
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": "Image verified, but OCR is disabled.",
            "total_pages": 1,
            "processed_pages": 1,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 1,
            "ocr_engine": ocr_engine_name,
            "extraction_errors": errors,
            "extraction_timestamp": ts,
        }

    ocr_text, ocr_err = _run_ocr_on_image_bytes(file_bytes, preprocess=True)
    if ocr_err:
        errors.append(ocr_err)

    if not ocr_text:
        if not errors:
            errors.append("OCR returned empty text for this image.")
        return {
            "is_readable": False,
            "extracted_text": "",
            "extraction_status": "EXTRACTION_FAILED",
            "note": "Image verified, but no readable text could be extracted via OCR.",
            "total_pages": 1,
            "processed_pages": 1,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 1,
            "ocr_engine": ocr_engine_name,
            "extraction_errors": errors,
            "extraction_timestamp": ts,
        }

    tagged_text = f"[Page 1 | OCR]\n{ocr_text}"
    return {
        "is_readable": True,
        "extracted_text": tagged_text,
        "extraction_status": "OCR_EXTRACTED",
        "note": f"OCR_EXTRACTED: extracted {len(ocr_text)} characters from image.",
        "total_pages": 1,
        "processed_pages": 1,
        "native_text_len": 0,
        "ocr_text_len": len(ocr_text),
        "pages_requiring_ocr": 1,
        "ocr_engine": ocr_engine_name,
        "extraction_errors": errors,
        "extraction_timestamp": ts,
    }


def extract_document_content_detailed(filename: str, file_bytes: bytes) -> Dict[str, Any]:
    """
    Extracts readable text and rich OCR/extraction diagnostics from PDFs or images.
    """
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")
    if ext == "pdf":
        return _extract_pdf_detailed(file_bytes)
    if ext in ("png", "jpg", "jpeg"):
        return _extract_image_detailed(file_bytes)
    return {
        "is_readable": False,
        "extracted_text": "",
        "extraction_status": "EXTRACTION_FAILED",
        "note": "Unsupported file type.",
        "total_pages": 0,
        "processed_pages": 0,
        "native_text_len": 0,
        "ocr_text_len": 0,
        "pages_requiring_ocr": 0,
        "ocr_engine": get_ocr_engine_diagnostics().get("engine", "unavailable"),
        "extraction_errors": [f"Unsupported extension: .{ext}"],
        "extraction_timestamp": datetime.now(timezone.utc).isoformat(),
    }


def extract_document_content(filename: str, file_bytes: bytes) -> Tuple[bool, str, str]:
    """
    Backward-compatible wrapper returning (is_readable, extracted_text, note).
    """
    res = extract_document_content_detailed(filename, file_bytes)
    return bool(res["is_readable"]), str(res["extracted_text"]), str(res["note"])


def process_document_upload(
    application_id: str,
    slot_key: str,
    filename: str,
    file_bytes: bytes,
) -> Dict[str, Any]:
    """Validates, stores, and extracts content + rich OCR metadata for a single uploaded document."""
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
            "extraction_status": "EXTRACTION_FAILED",
            "review_status": "Requires Review",
            "extracted_text": "",
            "is_readable": False,
            "note": msg,
            "total_pages": 0,
            "processed_pages": 0,
            "native_text_len": 0,
            "ocr_text_len": 0,
            "pages_requiring_ocr": 0,
            "ocr_engine": get_ocr_engine_diagnostics().get("engine", "unavailable"),
            "extraction_errors": [msg],
            "extraction_timestamp": datetime.now(timezone.utc).isoformat(),
        }

    storage_path = save_uploaded_file(application_id, slot_key, filename, file_bytes)
    details = extract_document_content_detailed(filename, file_bytes)
    is_readable = bool(details["is_readable"])

    return {
        "slot_key": slot_key,
        "file_name": sanitize_filename(filename),
        "file_type": ext.upper(),
        "file_size_bytes": len(file_bytes),
        "storage_path": storage_path,
        "upload_status": "Uploaded",
        "classified_type": "Unrecognized Document",
        "extraction_status": details["extraction_status"],
        "review_status": "Pending Review" if is_readable else "Manual Review Required",
        "extracted_text": details["extracted_text"],
        "is_readable": is_readable,
        "note": details["note"],
        "total_pages": details["total_pages"],
        "processed_pages": details["processed_pages"],
        "native_text_len": details["native_text_len"],
        "ocr_text_len": details["ocr_text_len"],
        "pages_requiring_ocr": details["pages_requiring_ocr"],
        "ocr_engine": details["ocr_engine"],
        "extraction_errors": details["extraction_errors"],
        "extraction_timestamp": details["extraction_timestamp"],
    }
