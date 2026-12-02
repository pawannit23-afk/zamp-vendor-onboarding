"""
Part 4 regression tests for Hybrid PDF & Image OCR extraction (modules/document_processor.py).
Covers all 9 required OCR scenarios including the critical hybrid PDF regression test.
"""

from __future__ import annotations

import io
import os
import sys

import pymupdf
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import modules.document_processor as dp


def _render_text_png(lines: list[str], width: int = 1200, height: int = 380, dpi: int = 200) -> bytes:
    """Renders crisp vector text to PNG bytes via PyMuPDF (OS-font independent)."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    y = 70
    for line in lines:
        page.insert_text((50, y), line, fontsize=28, color=(0, 0, 0))
        y += 55
    pix = page.get_pixmap(dpi=dpi)
    png_bytes = pix.tobytes("png")
    doc.close()
    return png_bytes


def _make_native_pdf(pages_lines: list[list[str]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages_lines:
        page = doc.new_page(width=612, height=792)
        y = 72
        for line in lines:
            page.insert_text((50, y), line, fontsize=14, color=(0, 0, 0))
            y += 28
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _make_scanned_pdf(png_bytes: bytes) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(pymupdf.Rect(36, 72, 576, 360), stream=png_bytes)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _make_hybrid_pdf(native_lines: list[str], embedded_png_bytes: bytes) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    y = 60
    for line in native_lines:
        page.insert_text((45, y), line, fontsize=12, color=(0, 0, 0))
        y += 20
    page.insert_image(pymupdf.Rect(36, 200, 576, 520), stream=embedded_png_bytes)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_selectable_text_pdf():
    pdf_bytes = _make_native_pdf([
        [
            "CERTIFICATE OF INCORPORATION",
            "Legal Name: TechNova Cloud Pvt Ltd",
            "CIN: U72900KA2019PTC123456",
            "Registered Office: 42 Koramangala, Bengaluru, Karnataka",
        ]
    ])
    res = dp.extract_document_content_detailed("native_coi.pdf", pdf_bytes)
    assert res["is_readable"] is True
    assert res["total_pages"] == 1
    assert res["processed_pages"] == 1
    assert res["native_text_len"] > 50
    assert res["extraction_status"] in ("NATIVE_EXTRACTED", "HYBRID_EXTRACTED")
    assert "[Page 1 | Native]" in res["extracted_text"]
    assert "TechNova Cloud Pvt Ltd" in res["extracted_text"]
    assert "U72900KA2019PTC123456" in res["extracted_text"]


def test_fully_scanned_pdf_ocr_extracted():
    img_bytes = _render_text_png([
        "CERTIFICATE OF INCORPORATION",
        "ACME GLOBAL TECHNOLOGIES PRIVATE LIMITED",
        "CIN U72900KA2021PTC148902",
    ])
    pdf_bytes = _make_scanned_pdf(img_bytes)
    res = dp.extract_document_content_detailed("scanned_coi.pdf", pdf_bytes)

    assert res["is_readable"] is True
    assert res["native_text_len"] == 0
    assert res["ocr_text_len"] > 0
    assert res["extraction_status"] == "OCR_EXTRACTED"
    assert "[Page 1 | OCR]" in res["extracted_text"]
    upper = res["extracted_text"].upper()
    assert "ACME" in upper
    assert "U72900KA2021PTC148902" in upper


def test_critical_hybrid_pdf_runs_ocr_despite_selectable_text():
    """
    Critical regression test: single PDF page with >= 40 chars of selectable irrelevant text
    AND an embedded image containing company name + CIN must STILL run OCR and recover both.
    """
    irrelevant_native = [
        "Standard Vendor Compliance Cover Header Document Reference FORM-2026-0091.",
        "This header block intentionally exceeds forty selectable characters for testing.",
    ]
    assert sum(len(x) for x in irrelevant_native) >= 40

    embedded_img = _render_text_png([
        "ZENITH INFRASTRUCTURE PVT LTD",
        "CIN U45200MH2020PTC334455",
    ])
    pdf_bytes = _make_hybrid_pdf(irrelevant_native, embedded_img)
    res = dp.extract_document_content_detailed("hybrid_coi.pdf", pdf_bytes)

    assert res["is_readable"] is True
    assert res["native_text_len"] >= 40
    assert res["ocr_text_len"] > 0
    assert res["extraction_status"] == "HYBRID_EXTRACTED"
    assert "[Page 1 | Native]" in res["extracted_text"]
    assert "[Page 1 | OCR]" in res["extracted_text"]
    upper = res["extracted_text"].upper()
    assert "ZENITH" in upper
    assert "U45200MH2020PTC334455" in upper


def test_multipage_pdf_respects_ocr_max_pages_partially_extracted(monkeypatch):
    monkeypatch.setattr(dp, "OCR_MAX_PAGES", 2)
    pdf_bytes = _make_native_pdf([
        ["Page 1: GST Registration Certificate 29AABCT1234K1Z5"],
        ["Page 2: Permanent Account Number AABCT1234K"],
        ["Page 3: Appendix Beyond Max Pages"],
    ])
    res = dp.extract_document_content_detailed("multipage.pdf", pdf_bytes)
    assert res["is_readable"] is True
    assert res["total_pages"] == 3
    assert res["processed_pages"] == 2
    assert res["extraction_status"] == "PARTIALLY_EXTRACTED"
    assert any("OCR_MAX_PAGES" in err for err in res["extraction_errors"])
    assert "Appendix Beyond Max Pages" not in res["extracted_text"]


def test_rotated_and_low_quality_scanned_page():
    raw_png = _render_text_png([
        "TAX REGISTRATION",
        "GSTIN 29AABCT1234K1Z5",
    ], width=800, height=220, dpi=120)

    # Downscale to low-res & attach EXIF Orientation=6 (rotated 90 deg CW / stored rotated)
    with Image.open(io.BytesIO(raw_png)) as im:
        small = im.resize((420, 120), Image.Resampling.BILINEAR)
        # Rotate content -90 deg and tag EXIF Orientation=6 (270/90 CW restore) so exif_transpose restores it
        rotated = small.rotate(90, expand=True)
        exif = rotated.getexif()
        exif[0x0112] = 6
        buf = io.BytesIO()
        rotated.save(buf, format="JPEG", quality=65, exif=exif.tobytes())
        low_q_jpg = buf.getvalue()

    preprocessed, prep_err = dp.preprocess_image_for_ocr(low_q_jpg)
    assert prep_err is None and len(preprocessed) > 0
    with Image.open(io.BytesIO(preprocessed)) as proc_im:
        # Must be EXIF-transposed back to landscape, upscaled (2.5x -> 1050x300), and grayscale ('L')
        assert proc_im.mode == "L"
        assert proc_im.size[0] > proc_im.size[1]
        assert proc_im.size[0] == 1050 and proc_im.size[1] == 300

    res = dp.extract_document_content_detailed("rotated_low_quality.jpg", low_q_jpg)
    assert res["is_readable"] is True
    assert res["extraction_status"] == "OCR_EXTRACTED"
    assert "29AABCT1234K1Z5" in res["extracted_text"].upper()


def test_image_file_containing_text():
    png_bytes = _render_text_png([
        "INCOME TAX DEPARTMENT",
        "PERMANENT ACCOUNT NUMBER",
        "AABCT1234K",
    ])
    res = dp.extract_document_content_detailed("pan_card.png", png_bytes)
    assert res["is_readable"] is True
    assert res["extraction_status"] == "OCR_EXTRACTED"
    assert res["native_text_len"] == 0
    assert res["ocr_text_len"] > 0
    assert "[Page 1 | OCR]" in res["extracted_text"]
    assert "AABCT1234K" in res["extracted_text"].upper()


def test_ocr_initialization_failure_records_diagnostics(monkeypatch):
    monkeypatch.setattr(dp, "_OCR_ENGINE_CACHE", None)
    monkeypatch.setattr(dp, "_OCR_ENGINE_INIT_ATTEMPTED", False)

    import rapidocr_onnxruntime

    def broken_rapidocr(*args, **kwargs):
        raise RuntimeError("mock onnx init failure")

    monkeypatch.setattr(rapidocr_onnxruntime, "RapidOCR", broken_rapidocr)

    # Scanned image fails cleanly with diagnostics
    png_bytes = _render_text_png(["AABCT1234K"])
    res_img = dp.extract_document_content_detailed("scan.png", png_bytes)
    assert res_img["is_readable"] is False
    assert res_img["extraction_status"] == "EXTRACTION_FAILED"
    diag = dp.get_ocr_engine_diagnostics()
    assert diag["available"] is False
    assert diag["error_category"] == "init_error"
    assert "mock onnx init failure" in diag["error_message"]
    assert any("mock onnx init failure" in err for err in res_img["extraction_errors"])

    # Scanned PDF with 0 native text also results in EXTRACTION_FAILED with diagnostic error
    scanned_pdf = _make_scanned_pdf(png_bytes)
    res_pdf = dp.extract_document_content_detailed("scan.pdf", scanned_pdf)
    assert res_pdf["is_readable"] is False
    assert res_pdf["extraction_status"] == "EXTRACTION_FAILED"
    assert any("mock onnx init failure" in err for err in res_pdf["extraction_errors"])


def test_pdf_rendering_failure_returns_extraction_failed(monkeypatch):
    png_bytes = _render_text_png(["29AABCT1234K1Z5"])
    scanned_pdf = _make_scanned_pdf(png_bytes)

    monkeypatch.setattr(
        dp,
        "_open_pymupdf_doc",
        lambda _bytes: (None, "PDF render open failed (RuntimeError): mock render failure"),
    )
    res = dp.extract_document_content_detailed("render_fail.pdf", scanned_pdf)
    assert res["is_readable"] is False
    assert res["extraction_status"] == "EXTRACTION_FAILED"
    assert any("mock render failure" in err for err in res["extraction_errors"])


def test_blank_image_returns_extraction_failed():
    blank = Image.new("RGB", (300, 300), (255, 255, 255))
    buf = io.BytesIO()
    blank.save(buf, format="PNG")
    res = dp.extract_document_content_detailed("blank.png", buf.getvalue())
    assert res["is_readable"] is False
    assert res["extraction_status"] == "EXTRACTION_FAILED"
    assert res["extracted_text"] == ""
    assert len(res["extraction_errors"]) >= 1
