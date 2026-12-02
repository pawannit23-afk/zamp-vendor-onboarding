"""
12-Stage Live Workflow Processor (Step 8).
Orchestrates real backend execution across all modules, measures real stage timings,
and persists application state, documents, validations, logs, and decision history to SQLite.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

from config import DB_PATH
from database import (
    append_decision_history,
    get_application,
    promote_application_to_vendor,
    replace_application_documents,
    save_processing_logs,
    save_validation_results,
    upsert_application,
)
from modules.audit_logger import build_stage_log
from modules.communication_generator import generate_followup_message
from modules.decision_engine import generate_decision
from modules.document_classifier import classify_and_build_checklist
from modules.document_processor import process_document_upload
from modules.duplicate_detector import check_duplicates
from modules.external_verification import run_document_authenticity_checks
from modules.gemini_extractor import extract_vendor_information_with_gemini
from modules.storage_manager import StorageError, save_file
from modules.validation_engine import (
    validate_banking_details,
    validate_documents_and_consistency,
    validate_mandatory_fields,
    validate_tax_details,
)



def process_vendor_application(
    app_data: Dict[str, Any],
    raw_files: Optional[List[Dict[str, Any]]] = None,
    existing_docs: Optional[List[Dict[str, Any]]] = None,
    unstructured_text: str = "",
    run_ai_extraction: bool = True,
    db_path: str = DB_PATH,
    stage_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Executes the full 12-stage onboarding pipeline.
    - raw_files: list of {"slot_key", "file_name", "file_bytes"}
    - existing_docs: already-stored document records (e.g. when re-processing an application)
    """
    logs: List[Dict[str, Any]] = []
    app_id = app_data["application_id"]
    prev_app = get_application(app_id, db_path)
    prev_status = prev_app["status"] if prev_app else "NEW"

    def record_stage(log_entry: Dict[str, Any]) -> None:
        logs.append(log_entry)
        if stage_callback:
            stage_callback(log_entry)

    # STAGE 1: Application Received
    t0 = time.perf_counter()
    app_data["processing_status"] = "Processing"
    upsert_application(app_data, db_path)
    s1 = build_stage_log(
        1,
        "Application Received",
        "Completed",
        (time.perf_counter() - t0) * 1000,
        f"Application {app_id} logged for {app_data.get('legal_name') or 'New Vendor'}.",
        f"Submission method: {app_data.get('submission_method', 'Structured Form')}",
    )
    record_stage(s1)

    # STAGE 2: Document Processing Started
    t0 = time.perf_counter()
    processed_docs: List[Dict[str, Any]] = list(existing_docs or [])
    if raw_files:
        processed_docs = []
        for f in raw_files:
            slot_key = f.get("slot_key", "other_compliance")
            filename = f.get("file_name", "document.pdf")
            file_bytes = f.get("file_bytes", b"")
            doc_rec = process_document_upload(
                application_id=app_id,
                slot_key=slot_key,
                filename=filename,
                file_bytes=file_bytes,
            )
            if doc_rec.get("upload_status") != "Invalid":
                try:
                    storage_meta = save_file(
                        application_id=app_id,
                        slot_key=slot_key,
                        filename=filename,
                        file_bytes=file_bytes,
                    )
                except StorageError as exc:
                    s2_fail = build_stage_log(
                        2,
                        "Document Processing",
                        "Failed",
                        (time.perf_counter() - t0) * 1000,
                        f"Storage upload failed for '{filename}'.",
                        str(exc),
                        error_message=str(exc),
                    )
                    record_stage(s2_fail)
                    save_processing_logs(app_id, logs, db_path)
                    raise
                doc_rec["storage_provider"] = storage_meta.get("storage_provider", "")
                doc_rec["storage_key"] = storage_meta.get("storage_key", "")
                if storage_meta.get("storage_path"):
                    doc_rec["storage_path"] = storage_meta["storage_path"]
                doc_rec["mime_type"] = storage_meta.get("mime_type", "")
                doc_rec["file_size"] = storage_meta.get("file_size", doc_rec.get("file_size_bytes", 0))
                doc_rec["checksum_sha256"] = storage_meta.get("checksum_sha256", "")
                doc_rec["upload_timestamp"] = storage_meta.get("upload_timestamp", "")
                if storage_meta.get("file_blob") is not None:
                    doc_rec["file_blob"] = storage_meta["file_blob"]
                elif file_bytes and doc_rec["storage_provider"] != "supabase_private":
                    doc_rec["file_blob"] = bytes(file_bytes)
            processed_docs.append(doc_rec)

    ocr_failed = any(
        d.get("extraction_status") == "EXTRACTION_FAILED"
        or (d.get("extraction_status") == "PARTIALLY_EXTRACTED" and bool(d.get("extraction_errors")))
        for d in processed_docs
    )
    unreadable_count = sum(
        1 for d in processed_docs
        if not d.get("is_readable", True) or d.get("extraction_status") == "EXTRACTION_FAILED"
    )
    s2_status = "Requires Review" if (unreadable_count > 0 or ocr_failed) else "Completed"
    s2_err = f"{unreadable_count} document(s) could not be read cleanly." if unreadable_count else ""
    s2 = build_stage_log(
        2,
        "Document Processing",
        s2_status,
        (time.perf_counter() - t0) * 1000,
        f"Processed {len(processed_docs)} uploaded document(s).",
        ", ".join(f"{d['file_name']} ({d['extraction_status']})" for d in processed_docs) or "No documents attached.",
        error_message=s2_err,
    )
    record_stage(s2)

    # STAGE 3: AI Information Extraction
    t0 = time.perf_counter()
    ai_extraction: Dict[str, Any] = {
        "status": "SKIPPED",
        "error": "",
        "fields": {},
        "document_classifications": [],
        "conflicts": [],
        "needs_manual_review": False,
    }
    ai_extraction_failed = False

    if run_ai_extraction and (processed_docs or unstructured_text.strip()):
        ai_extraction = extract_vendor_information_with_gemini(processed_docs, unstructured_text)
        if ai_extraction["status"] == "SUCCESS":
            s3_status = "Requires Review" if ai_extraction.get("needs_manual_review") else "Completed"
            s3_desc = "Structured information extracted from uploaded documents."
            s3_err = ""
        else:
            # Never fabricate extraction! If submission was pure AI extraction (no structured fields), flag AI failure
            is_unstructured_only = app_data.get("submission_method") == "Document / AI Extraction" and not app_data.get("legal_name")
            ai_extraction_failed = is_unstructured_only or bool(unstructured_text.strip())
            s3_status = "Requires Review" if ai_extraction_failed else "Requires Review"
            s3_desc = "Automatic document reading was unavailable; proceeding with provided form details."
            s3_err = ai_extraction.get("error", "")
    else:
        s3_status = "Completed"
        s3_desc = "Structured form information provided directly by applicant."
        s3_err = ""

    app_data["ai_extraction_json"] = json.dumps(ai_extraction)
    s3 = build_stage_log(
        3,
        "AI Information Extraction",
        s3_status,
        (time.perf_counter() - t0) * 1000,
        s3_desc,
        f"Status: {ai_extraction['status']}",
        error_message=s3_err,
    )
    record_stage(s3)

    # STAGE 4: Document Classification
    t0 = time.perf_counter()
    checklist_info = classify_and_build_checklist(
        uploaded_docs=processed_docs,
        country=app_data.get("country", "India"),
        vendor_category=app_data.get("vendor_category", ""),
        gemini_classifications=ai_extraction.get("document_classifications"),
    )
    for d in processed_docs:
        d["document_id"] = d.get("document_id") or f"DOC-{uuid.uuid4().hex[:12].upper()}"
        d["vendor_id"] = str(app_data.get("vendor_id") or "")
        d["document_type"] = d.get("document_type_id") or d.get("classified_type") or "UNRECOGNIZED"
        d["processing_status"] = d.get("extraction_status") or d.get("processing_status") or "Pending"
        if not d.get("extraction_metadata_json"):
            d["extraction_metadata_json"] = json.dumps(
                {
                    "document_type_id": d.get("document_type_id", "UNRECOGNIZED"),
                    "total_pages": d.get("total_pages", 0),
                    "processed_pages": d.get("processed_pages", 0),
                    "native_text_len": d.get("native_text_len", 0),
                    "ocr_text_len": d.get("ocr_text_len", 0),
                    "pages_requiring_ocr": d.get("pages_requiring_ocr", 0),
                    "ocr_engine": d.get("ocr_engine", ""),
                    "extraction_errors": d.get("extraction_errors", []),
                    "extraction_timestamp": d.get("extraction_timestamp", ""),
                    "note": d.get("note", ""),
                }
            )
    unrec = checklist_info.get("unrecognized_docs", [])
    s4_status = "Requires Review" if unrec else "Completed"
    s4 = build_stage_log(
        4,
        "Document Classification",
        s4_status,
        (time.perf_counter() - t0) * 1000,
        f"Classified {len(processed_docs)} document(s) against required checklist.",
        f"Unrecognized: {', '.join(unrec)}" if unrec else "All uploaded documents classified.",
    )
    record_stage(s4)

    # STAGE 5: Completeness Validation
    t0 = time.perf_counter()
    v_completeness = validate_mandatory_fields(app_data, checklist_info.get("missing_mandatory", []))
    s5 = build_stage_log(
        5,
        "Completeness Validation",
        "Completed" if v_completeness["result"] == "PASS" else "Requires Review",
        (time.perf_counter() - t0) * 1000,
        v_completeness["explanation"],
        v_completeness.get("evidence", ""),
    )
    record_stage(s5)

    # STAGE 6: Tax Validation
    t0 = time.perf_counter()
    v_tax = validate_tax_details(app_data)
    tax_needs_review = any(r["result"] != "PASS" for r in v_tax)
    s6 = build_stage_log(
        6,
        "Tax Validation",
        "Requires Review" if tax_needs_review else "Completed",
        (time.perf_counter() - t0) * 1000,
        "; ".join(r["explanation"] for r in v_tax),
    )
    record_stage(s6)

    # STAGE 7: Banking Validation
    t0 = time.perf_counter()
    v_bank = validate_banking_details(app_data)
    bank_needs_review = any(r["result"] != "PASS" for r in v_bank)
    s7 = build_stage_log(
        7,
        "Banking Validation",
        "Requires Review" if bank_needs_review else "Completed",
        (time.perf_counter() - t0) * 1000,
        "; ".join(r["explanation"] for r in v_bank),
    )
    record_stage(s7)

    # STAGE 8: Duplicate Detection
    t0 = time.perf_counter()
    v_dup = check_duplicates(
        application_id=app_id,
        legal_name=app_data.get("legal_name", ""),
        gstin=app_data.get("gstin", ""),
        pan=app_data.get("pan", ""),
        db_path=db_path,
    )
    dup_status = "Failed" if v_dup["result"] == "FAIL" else ("Requires Review" if v_dup["result"] != "PASS" else "Completed")
    s8 = build_stage_log(
        8,
        "Duplicate Detection",
        dup_status,
        (time.perf_counter() - t0) * 1000,
        v_dup["explanation"],
        v_dup.get("evidence", ""),
    )
    record_stage(s8)

    # STAGE 9: Consistency Validation
    t0 = time.perf_counter()
    v_consistency = validate_documents_and_consistency(app_data, processed_docs, checklist_info, ai_extraction)
    cons_needs_review = any(r["result"] != "PASS" for r in v_consistency)
    s9 = build_stage_log(
        9,
        "Information Consistency Check",
        "Requires Review" if cons_needs_review else "Completed",
        (time.perf_counter() - t0) * 1000,
        "; ".join(r["explanation"] for r in v_consistency) or "Consistency checks completed.",
    )
    record_stage(s9)

    # STAGE 10: Document Authenticity Check (Sandbox / Registry)
    t0 = time.perf_counter()
    v_auth = run_document_authenticity_checks(app_data)
    auth_fail = any(r["result"] == "FAIL" for r in v_auth)
    auth_review = any(r["result"] != "PASS" for r in v_auth)
    auth_stage_status = "Failed" if auth_fail else ("Requires Review" if auth_review else "Completed")
    s10_auth = build_stage_log(
        10,
        "Document Authenticity Check",
        auth_stage_status,
        (time.perf_counter() - t0) * 1000,
        "; ".join(r["explanation"] for r in v_auth),
    )
    record_stage(s10_auth)

    all_validations = [v_completeness] + v_tax + v_bank + [v_dup] + v_consistency + v_auth

    # STAGE 11: Decision Generation
    t0 = time.perf_counter()
    decision = generate_decision(
        app_id,
        all_validations,
        ai_extraction_failed=ai_extraction_failed,
        ocr_failed=ocr_failed,
        missing_mandatory_docs=checklist_info.get("missing_mandatory") or [],
    )
    followup = generate_followup_message(app_data, decision)
    s11_dec = build_stage_log(
        11,
        "Decision Generation",
        "Completed",
        (time.perf_counter() - t0) * 1000,
        f"Outcome determined: {decision['status']}.",
        decision["reason"],
    )
    record_stage(s11_dec)

    # STAGE 12: Database Record Updated
    t0 = time.perf_counter()
    app_data["status"] = decision["status"]
    app_data["processing_status"] = "Completed"
    app_data["decision_reason"] = decision["reason"]
    app_data["human_review_required"] = 1 if decision["human_review_required"] else 0
    app_data["followup_subject"] = followup["subject"]
    app_data["followup_message"] = followup["message"]

    upsert_application(app_data, db_path)
    replace_application_documents(app_id, processed_docs, db_path)
    save_validation_results(app_id, all_validations, db_path)
    append_decision_history(
        application_id=app_id,
        previous_status=prev_status,
        new_status=decision["status"],
        decision_source="Deterministic Rule Engine",
        reviewer_name="Automated Pipeline",
        reason=decision["reason"],
        override_flag=False,
        db_path=db_path,
    )
    if decision["status"] == "APPROVED":
        promote_application_to_vendor(app_id, db_path)

    s12_db = build_stage_log(
        12,
        "Database Update",
        "Completed",
        (time.perf_counter() - t0) * 1000,
        f"Persisted application {app_id}, documents, validations, and audit trail.",
    )
    record_stage(s12_db)

    save_processing_logs(app_id, logs, db_path)

    return {
        "application": get_application(app_id, db_path),
        "documents": processed_docs,
        "checklist": checklist_info["checklist"],
        "validations": all_validations,
        "decision": decision,
        "followup": followup,
        "logs": logs,
        "ai_extraction": ai_extraction,
    }
