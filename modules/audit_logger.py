"""
Audit logging utilities for VendorFlow AI.
Ensures sensitive banking account numbers and API credentials are never written to logs in plain text.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict


def sanitize_log_text(text: str) -> str:
    """Redacts long numeric bank account strings and API keys from log messages."""
    if not text:
        return ""
    # Mask 9-18 digit bank account numbers if accidentally present
    sanitized = re.sub(r"\b(\d{5,14})(\d{4})\b", lambda m: ("*" * len(m.group(1))) + m.group(2), text)
    # Mask Gemini / Google API keys
    sanitized = re.sub(r"AIza[0-9A-Za-z\-_]{20,}", "AIza***REDACTED***", sanitized)
    return sanitized


def build_stage_log(
    stage_number: int,
    stage_name: str,
    status: str,
    duration_ms: float,
    description: str,
    details: str = "",
    error_message: str = "",
) -> Dict[str, Any]:
    return {
        "stage_number": stage_number,
        "stage_name": stage_name,
        "status": status,  # Completed, Failed, Requires Review, Processing, Waiting
        "execution_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "duration_ms": round(float(duration_ms), 2),
        "description": sanitize_log_text(description),
        "details": sanitize_log_text(details),
        "error_message": sanitize_log_text(error_message),
    }
