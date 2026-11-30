"""
Vendor registration helpers: application ID generation, configurable document requirements,
and structured payload preparation.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List

from config import DEFAULT_REQUIRED_DOCS_BY_COUNTRY, DOCUMENT_SLOTS
from database import get_setting, mask_account_number


def generate_application_id() -> str:
    """Generates a unique application ID in format APP-YYYYMMDD-XXXX."""
    date_part = datetime.now().strftime("%Y%m%d")
    rand_part = uuid.uuid4().hex[:4].upper()
    return f"APP-{date_part}-{rand_part}"


def get_required_document_slots(country: str = "India", vendor_category: str = "") -> List[str]:
    """
    Returns required document slot keys based on country, vendor category, and saved settings.
    """
    if country == "India":
        configured = get_setting("required_docs_india", None)
        base = list(configured) if isinstance(configured, list) and configured else ["gst_certificate", "pan_document", "bank_proof"]
    else:
        base = list(DEFAULT_REQUIRED_DOCS_BY_COUNTRY.get(country, ["gst_certificate", "bank_proof"]))

    require_incorp = get_setting("require_incorporation_for_corp", False)
    if require_incorp and "incorporation_cert" not in base:
        base.append("incorporation_cert")

    # Category-specific rules: Logistics & Manufacturing require Address Proof
    if vendor_category in ("Logistics & Freight", "Manufacturing & Supply") and "address_proof" not in base:
        base.append("address_proof")

    return [s for s in base if s in DOCUMENT_SLOTS]


def build_application_record(
    form_data: Dict[str, Any],
    submission_method: str = "Structured Form",
    status: str = "SUBMITTED",
    is_sample: bool = False,
) -> Dict[str, Any]:
    app_id = form_data.get("application_id") or generate_application_id()
    raw_acct = str(form_data.get("account_number", "")).strip()
    masked_acct = form_data.get("account_number_masked") or mask_account_number(raw_acct)

    record = dict(form_data)
    record["application_id"] = app_id
    record["submission_method"] = submission_method
    record["account_number_masked"] = masked_acct
    record["status"] = status
    record["is_sample"] = 1 if is_sample else 0
    return record
