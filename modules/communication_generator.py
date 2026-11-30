"""
Automated Follow-Up Communication Generator (Step 6).
Drafts clear, polite, non-accusatory vendor follow-up messages for PENDING applications
using Google Gemini when available, with an honest template fallback.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

import requests
from google import genai
from google.genai import types

from config import (
    GEMINI_MODEL_NAME,
    GEMINI_TIMEOUT_SECONDS,
    GROQ_TEXT_MODEL,
    get_gemini_api_key,
    get_groq_api_key,
)


def _template_followup(app_data: Dict[str, Any], decision: Dict[str, Any]) -> Dict[str, str]:
    vendor_name = app_data.get("legal_name") or "Vendor Partner"
    contact_person = app_data.get("contact_person") or "Team"
    app_id = decision.get("application_id", "")
    status = decision.get("status", "PENDING")

    if status == "APPROVED":
        return {
            "subject": f"Vendor Onboarding Approved — {vendor_name} ({app_id})",
            "message": (
                f"Dear {contact_person},\n\n"
                f"Your vendor onboarding application ({app_id}) for {vendor_name} has been approved.\n"
                "Your company profile is now active in our vendor directory.\n\n"
                "Best regards,\nProcurement Operations Team"
            ),
            "source": "Standard Template",
        }

    if status == "REJECTED":
        issues = "\n".join(f"- {v['explanation']}" for v in decision.get("failed_validations", []))
        return {
            "subject": f"Vendor Onboarding Update — {vendor_name} ({app_id})",
            "message": (
                f"Dear {contact_person},\n\n"
                f"Thank you for submitting application {app_id} for {vendor_name}. "
                "At this time, we are unable to proceed with this registration due to the following:\n\n"
                f"{issues}\n\n"
                "If you believe this is in error, please contact our procurement desk.\n\n"
                "Best regards,\nProcurement Operations Team"
            ),
            "source": "Standard Template",
        }

    # PENDING
    findings = decision.get("warnings", [])
    bullet_lines = []
    for item in findings:
        bullet_lines.append(f"- {item['explanation']} Next step: {item.get('suggested_action', 'Please provide clarification.')}")
    if not bullet_lines:
        bullet_lines.append("- Additional verification is required before we can complete your onboarding.")

    bullets_str = "\n".join(bullet_lines)
    return {
        "subject": f"Action Required: Additional Information for Vendor Onboarding ({app_id})",
        "message": (
            f"Dear {contact_person},\n\n"
            f"Thank you for submitting your vendor onboarding application ({app_id}) for {vendor_name}.\n"
            "Before we can finalize your approval, we kindly ask you to review and provide the following items:\n\n"
            f"{bullets_str}\n\n"
            "Please reply with the updated details or documents at your earliest convenience.\n\n"
            "Best regards,\nProcurement Operations Team"
        ),
        "source": "Standard Template (AI unavailable or not used)",
    }


def generate_followup_message(app_data: Dict[str, Any], decision: Dict[str, Any]) -> Dict[str, str]:
    """
    Generates a vendor follow-up message grounded strictly in actual validation findings.
    Never makes unsupported accusations.
    """
    status = decision.get("status", "PENDING")
    if status != "PENDING":
        return _template_followup(app_data, decision)

    api_key = get_gemini_api_key()
    groq_key = get_groq_api_key()
    if not api_key and not groq_key:
        return _template_followup(app_data, decision)

    findings = [
        {"issue": w["explanation"], "action": w.get("suggested_action", "")}
        for w in decision.get("warnings", [])
    ]
    prompt = (
        "You are a polite, professional enterprise procurement coordinator. "
        "Draft a follow-up email to a vendor whose onboarding application is currently PENDING.\n"
        "RULES:\n"
        "1. Address the contact person and company politely.\n"
        "2. State only the verified findings provided below.\n"
        "3. Explain clearly what action or document is needed.\n"
        "4. Never accuse the vendor of fraud or bad intent.\n"
        "5. Subject line MUST start with 'Action Required:' and describe the missing/pending items.\n"
        "6. Return valid JSON with exact keys: 'subject' and 'message'.\n\n"

        f"Application ID: {decision.get('application_id')}\n"
        f"Company Name: {app_data.get('legal_name') or 'Vendor Partner'}\n"
        f"Contact Person: {app_data.get('contact_person') or 'Team'}\n"
        f"Findings: {json.dumps(findings)}\n"
    )

    if api_key:
        try:
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_SECONDS * 1000),
            )
            resp = client.models.generate_content(
                model=GEMINI_MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            parsed = json.loads((resp.text or "").strip())
            if parsed.get("subject") and parsed.get("message"):
                subj = str(parsed["subject"]).strip()
                if "action required" not in subj.lower():
                    subj = f"Action Required: {subj}"
                return {
                    "subject": subj,
                    "message": str(parsed["message"]),
                    "source": "Google Gemini AI",
                }
        except Exception:
            pass

    if groq_key:
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": GROQ_TEXT_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "response_format": {"type": "json_object"},
                },
                timeout=GEMINI_TIMEOUT_SECONDS,
            )
            if resp.status_code == 200:
                parsed = json.loads(resp.json()["choices"][0]["message"]["content"])
                if parsed.get("subject") and parsed.get("message"):
                    subj = str(parsed["subject"]).strip()
                    if "action required" not in subj.lower():
                        subj = f"Action Required: {subj}"
                    return {
                        "subject": subj,
                        "message": str(parsed["message"]),
                        "source": "Groq Free AI",
                    }
        except Exception:
            pass


    return _template_followup(app_data, decision)
