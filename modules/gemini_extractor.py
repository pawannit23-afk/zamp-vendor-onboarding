"""
AI Document Extraction Module for VendorFlow AI.
Supports:
  1. Google Gemini API (`google-genai` SDK)
  2. Free-tier Groq API (Text & Vision models for real PAN cards, GST certificates, and cancelled cheques)
Never fabricates missing data or fakes extraction results if AI services are unavailable.
"""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Dict, List

import requests
from google import genai
from google.genai import types

from config import (
    GEMINI_MODEL_NAME,
    GEMINI_TIMEOUT_SECONDS,
    GROQ_FALLBACK_MODELS,
    GROQ_TEXT_MODEL,
    GROQ_VISION_MODEL,
    get_gemini_api_key,
    get_groq_api_key,
)


EXTRACTED_FIELD_KEYS = [
    "legal_name",
    "trade_name",
    "business_type",
    "country",
    "address",
    "city",
    "state",
    "postal_code",
    "contact_person",
    "contact_email",
    "contact_phone",
    "gstin",
    "pan",
    "bank_account_holder",
    "bank_name",
    "account_number",
    "ifsc_code",
    "account_type",
    "registration_number",
    "document_dates",
]

EXTRACTION_PROMPT = """
You are a precise procurement data extraction assistant.
Analyze the provided vendor documents (including real Indian GST REG-06 certificates, PAN cards, cancelled cheques, or incorporation certificates) and/or unstructured submission text.

Extract ONLY facts explicitly present in the source material.
CRITICAL RULES:
1. NEVER invent, guess, or assume missing information.
2. If a field is not explicitly present, set "value" to null.
3. For each field, provide:
   - "value": string or null
   - "source_document": exact filename or "Unstructured Text" where found (or null)
   - "confidence": "High", "Medium", or "Low" (or null if value is null)
   - "requires_human_confirmation": boolean (true if uncertain, handwritten, partial, or conflicting)
4. Also return:
   - "document_classifications": list of {"file_name": str, "document_type": str} using only:
     ["GST Certificate", "PAN Document", "Bank Proof", "Certificate of Incorporation", "Address Proof", "MSME Certificate", "Other", "Unrecognized Document"]
   - "conflicts": list of plain-English strings describing any conflicting values across documents.

Return a single valid JSON object with top-level keys:
"fields" (containing keys: legal_name, trade_name, business_type, country, address, city, state, postal_code, contact_person, contact_email, contact_phone, gstin, pan, bank_account_holder, bank_name, account_number, ifsc_code, account_type, registration_number, document_dates),
"document_classifications", and "conflicts".
"""


def check_gemini_connection() -> Dict[str, Any]:
    """Tests whether Gemini or Groq API is configured and reachable without exposing keys."""
    gem_key = get_gemini_api_key()
    groq_key = get_groq_api_key()

    if gem_key:
        try:
            client = genai.Client(api_key=gem_key)
            resp = client.models.generate_content(
                model=GEMINI_MODEL_NAME,
                contents="Reply with OK",
                config=types.GenerateContentConfig(temperature=0.0, max_output_tokens=10),
            )
            if resp and resp.text:
                return {"configured": True, "connected": True, "message": f"Connected to Google Gemini ({GEMINI_MODEL_NAME})."}
        except Exception as exc:
            if not groq_key:
                detail = str(exc).replace(gem_key, "***")[:180]
                return {"configured": True, "connected": False, "message": f"Gemini connection failed ({type(exc).__name__}): {detail}"}

    if groq_key:
        try:
            resp = requests.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {groq_key}"},
                timeout=10,
            )
            if resp.status_code == 200:
                models_data = resp.json().get("data", [])
                available_ids = [m.get("id") for m in models_data if isinstance(m, dict)]
                active_model = GROQ_TEXT_MODEL if GROQ_TEXT_MODEL in available_ids else (available_ids[0] if available_ids else GROQ_TEXT_MODEL)
                return {"configured": True, "connected": True, "message": f"Connected to Free-Tier Groq AI ({active_model})."}
            elif resp.status_code == 401:
                return {"configured": True, "connected": False, "message": "Invalid Groq API key (Authentication Failed)."}
            else:
                return {"configured": True, "connected": False, "message": f"Groq returned status {resp.status_code}."}
        except Exception as exc:
            return {"configured": True, "connected": False, "message": f"Groq connection failed ({type(exc).__name__})."}


    return {
        "configured": False,
        "connected": False,
        "message": "No AI API key configured (Gemini or free Groq).",
    }


def _empty_extraction_fields() -> Dict[str, Dict[str, Any]]:
    return {
        k: {
            "value": None,
            "source_document": None,
            "confidence": None,
            "requires_human_confirmation": False,
        }
        for k in EXTRACTED_FIELD_KEYS
    }


def _normalize_parsed_result(parsed: Dict[str, Any], provider_label: str) -> Dict[str, Any]:
    normalized_fields = _empty_extraction_fields()
    raw_fields = parsed.get("fields", {})
    for key in EXTRACTED_FIELD_KEYS:
        item = raw_fields.get(key)
        if isinstance(item, dict):
            normalized_fields[key] = {
                "value": item.get("value"),
                "source_document": item.get("source_document"),
                "confidence": item.get("confidence"),
                "requires_human_confirmation": bool(item.get("requires_human_confirmation", False)),
            }

    return {
        "status": "SUCCESS",
        "provider": provider_label,
        "error": "",
        "fields": normalized_fields,
        "document_classifications": parsed.get("document_classifications", []),
        "conflicts": parsed.get("conflicts", []),
        "needs_manual_review": any(
            f.get("requires_human_confirmation") for f in normalized_fields.values()
        )
        or bool(parsed.get("conflicts")),
    }


def _extract_with_groq(
    groq_key: str,
    documents: List[Dict[str, Any]],
    unstructured_text: str,
) -> Dict[str, Any]:
    user_parts: List[Dict[str, Any]] = [{"type": "text", "text": EXTRACTION_PROMPT}]
    has_images = False

    if unstructured_text.strip():
        user_parts.append({"type": "text", "text": f"--- UNSTRUCTURED SUBMISSION TEXT ---\n{unstructured_text.strip()}"})

    for doc in documents:
        fname = doc.get("file_name", "document")
        text = str(doc.get("extracted_text", "")).strip()
        storage_path = str(doc.get("storage_path", ""))
        ftype = str(doc.get("file_type", "")).upper()

        if text:
            user_parts.append({"type": "text", "text": f"--- DOCUMENT: {fname} ---\n{text[:12000]}"})
        if ftype in ("PNG", "JPG", "JPEG"):
            raw_bytes = doc.get("file_blob")
            if not raw_bytes and storage_path and os.path.exists(storage_path):
                with open(storage_path, "rb") as f:
                    raw_bytes = f.read()
            if raw_bytes:
                b64 = base64.b64encode(bytes(raw_bytes)).decode("utf-8")
                mime = "image/png" if ftype == "PNG" else "image/jpeg"
                user_parts.append({"type": "text", "text": f"--- IMAGE DOCUMENT: {fname} ---"})
                user_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                has_images = True

    models_to_try = [GROQ_VISION_MODEL] if has_images else GROQ_FALLBACK_MODELS
    last_err = ""
    for candidate_model in models_to_try:
        payload: Dict[str, Any] = {
            "model": candidate_model,
            "messages": [
                {"role": "system", "content": "You are a precise procurement data extraction assistant. Output strictly valid JSON."},
                {"role": "user", "content": user_parts if has_images else "\n\n".join(p["text"] for p in user_parts)},
            ],
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
        }
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json=payload,
                timeout=GEMINI_TIMEOUT_SECONDS,
            )
            if resp.status_code == 200:
                raw_text = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict) and "fields" in parsed:
                    return _normalize_parsed_result(parsed, f"Groq ({candidate_model})")
            last_err = f"Model {candidate_model} error ({resp.status_code}): {resp.text[:120]}"
        except Exception as exc:
            last_err = f"{candidate_model}: {exc}"

    raise ValueError(f"Groq extraction failed across available models ({last_err}).")



def extract_vendor_information_with_gemini(
    documents: List[Dict[str, Any]],
    unstructured_text: str = "",
    max_retries: int = 2,
) -> Dict[str, Any]:
    """
    Runs structured information extraction using Google Gemini (`google-genai`) or free-tier Groq.
    Returns an honest failure payload if no working API key is configured or extraction fails.
    """
    gemini_key = get_gemini_api_key()
    groq_key = get_groq_api_key()

    if not gemini_key and not groq_key:
        return {
            "status": "FAILED",
            "error": "AI extraction service is unavailable (no Gemini or Groq API key configured). Manual review or manual entry required.",
            "fields": _empty_extraction_fields(),
            "document_classifications": [],
            "conflicts": [],
            "needs_manual_review": True,
        }

    contents: List[Any] = [EXTRACTION_PROMPT]
    has_input = False

    if unstructured_text.strip():
        contents.append(f"--- UNSTRUCTURED SUBMISSION TEXT ---\n{unstructured_text.strip()}")
        has_input = True

    for doc in documents:
        fname = doc.get("file_name", "document")
        text = str(doc.get("extracted_text", "")).strip()
        storage_path = str(doc.get("storage_path", ""))
        ftype = str(doc.get("file_type", "")).upper()

        if text:
            contents.append(f"--- DOCUMENT: {fname} ---\n{text[:12000]}")
            has_input = True
        if ftype in ("PNG", "JPG", "JPEG"):
            try:
                img_bytes = doc.get("file_blob")
                if not img_bytes and storage_path and os.path.exists(storage_path):
                    with open(storage_path, "rb") as f:
                        img_bytes = f.read()
                if img_bytes:
                    mime = "image/png" if ftype == "PNG" else "image/jpeg"
                    contents.append(f"--- IMAGE DOCUMENT: {fname} ---")
                    contents.append(types.Part.from_bytes(data=bytes(img_bytes), mime_type=mime))
                    has_input = True
            except Exception:
                pass

    if not has_input:
        return {
            "status": "FAILED",
            "error": "No readable document text or images were available for AI extraction.",
            "fields": _empty_extraction_fields(),
            "document_classifications": [],
            "conflicts": [],
            "needs_manual_review": True,
        }

    last_error = ""
    if gemini_key:
        for attempt in range(max_retries + 1):
            try:
                client = genai.Client(
                    api_key=gemini_key,
                    http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_SECONDS * 1000),
                )
                response = client.models.generate_content(
                    model=GEMINI_MODEL_NAME,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.0,
                    ),
                )
                parsed = json.loads((response.text or "").strip())
                if not isinstance(parsed, dict) or "fields" not in parsed:
                    raise ValueError("Response JSON missing 'fields' object.")
                return _normalize_parsed_result(parsed, f"Google Gemini ({GEMINI_MODEL_NAME})")
            except json.JSONDecodeError:
                last_error = "We received an invalid response format from the AI service."
                break
            except Exception as exc:
                last_error = f"Gemini extraction failed ({type(exc).__name__})."
                if attempt < max_retries:
                    time.sleep(0.5 * (attempt + 1))

    if groq_key:
        try:
            return _extract_with_groq(groq_key, documents, unstructured_text)
        except Exception as exc:
            last_error = f"Groq extraction failed ({type(exc).__name__})."

    return {
        "status": "FAILED",
        "error": last_error or "AI extraction service is currently unavailable.",
        "fields": _empty_extraction_fields(),
        "document_classifications": [],
        "conflicts": [],
        "needs_manual_review": True,
    }
