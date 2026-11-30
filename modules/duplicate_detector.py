"""
Duplicate Detection Module for VendorFlow AI.
Queries SQLite vendor and application tables to detect exact GSTIN/PAN duplicates,
normalized company name matches, and repeated application submissions.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List

from config import DB_PATH
from database import get_connection, init_db

LEGAL_SUFFIXES = {
    "pvt", "ltd", "private", "limited", "llp", "inc", "incorporated",
    "corp", "corporation", "co", "company", "services", "solutions",
}


def normalize_company_name(name: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", str(name or "").lower())
    tokens = [t for t in cleaned.split() if t and t not in LEGAL_SUFFIXES]
    return " ".join(tokens)


def check_duplicates(
    application_id: str,
    legal_name: str,
    gstin: str,
    pan: str,
    db_path: str = DB_PATH,
) -> Dict[str, Any]:
    """
    Checks existing vendors and applications for duplicates.
    Returns structured validation findings distinguishing confirmed duplicates from possible matches.
    """
    init_db(db_path)
    clean_gstin = str(gstin or "").strip().upper()
    clean_pan = str(pan or "").strip().upper()
    norm_name = normalize_company_name(legal_name)

    exact_vendor_matches: List[Dict[str, str]] = []
    possible_vendor_matches: List[Dict[str, str]] = []
    repeated_applications: List[Dict[str, str]] = []

    with get_connection(db_path) as conn:
        vendors = conn.execute("SELECT vendor_id, legal_name, gstin, pan, onboarding_status FROM vendors").fetchall()
        for v in vendors:
            v_gst = str(v["gstin"] or "").upper()
            v_pan = str(v["pan"] or "").upper()
            v_norm = normalize_company_name(v["legal_name"])

            if clean_gstin and v_gst and clean_gstin == v_gst:
                exact_vendor_matches.append({
                    "vendor_id": v["vendor_id"],
                    "legal_name": v["legal_name"],
                    "match_type": "Exact GSTIN Match",
                })
            elif clean_pan and v_pan and clean_pan == v_pan:
                exact_vendor_matches.append({
                    "vendor_id": v["vendor_id"],
                    "legal_name": v["legal_name"],
                    "match_type": "Exact PAN Match",
                })
            elif norm_name and v_norm:
                ratio = difflib.SequenceMatcher(None, norm_name, v_norm).ratio()
                if ratio >= 0.95:
                    exact_vendor_matches.append({
                        "vendor_id": v["vendor_id"],
                        "legal_name": v["legal_name"],
                        "match_type": "Exact Normalized Company Name",
                    })
                elif ratio >= 0.78:
                    possible_vendor_matches.append({
                        "vendor_id": v["vendor_id"],
                        "legal_name": v["legal_name"],
                        "match_type": f"Similar Company Name ({round(ratio * 100)}% match)",
                    })

        apps = conn.execute(
            """
            SELECT application_id, legal_name, gstin, status
            FROM vendor_applications
            WHERE application_id != ? AND status != 'REJECTED'
            """,
            (application_id,),
        ).fetchall()
        for a in apps:
            a_gst = str(a["gstin"] or "").upper()
            a_norm = normalize_company_name(a["legal_name"])
            if (clean_gstin and a_gst and clean_gstin == a_gst) or (norm_name and a_norm and norm_name == a_norm):
                repeated_applications.append({
                    "application_id": a["application_id"],
                    "legal_name": a["legal_name"],
                    "status": a["status"],
                })

    if exact_vendor_matches:
        m = exact_vendor_matches[0]
        return {
            "validation_name": "Duplicate Vendor Detection",
            "result": "FAIL",
            "is_confirmed_duplicate": True,
            "is_possible_duplicate": False,
            "explanation": f"A vendor with these registration details already exists ({m['legal_name']} — {m['vendor_id']}, matched via {m['match_type']}).",
            "evidence": f"Existing Vendor ID: {m['vendor_id']} | Match: {m['match_type']}",
            "suggested_action": "Block duplicate vendor creation and review existing vendor record.",
        }

    if possible_vendor_matches:
        m = possible_vendor_matches[0]
        return {
            "validation_name": "Duplicate Vendor Detection",
            "result": "MANUAL_REVIEW",
            "is_confirmed_duplicate": False,
            "is_possible_duplicate": True,
            "explanation": f"Possible existing vendor match found ({m['legal_name']} — {m['vendor_id']}, {m['match_type']}).",
            "evidence": f"Existing Vendor ID: {m['vendor_id']} | {m['match_type']}",
            "suggested_action": "Confirm whether this is a subsidiary or an existing vendor before approving.",
        }

    if repeated_applications:
        a = repeated_applications[0]
        return {
            "validation_name": "Duplicate Vendor Detection",
            "result": "WARNING",
            "is_confirmed_duplicate": False,
            "is_possible_duplicate": True,
            "explanation": f"An earlier application ({a['application_id']}, status: {a['status']}) already exists for this vendor.",
            "evidence": f"Existing Application: {a['application_id']} ({a['status']})",
            "suggested_action": "Review the prior application to avoid duplicate processing.",
        }

    return {
        "validation_name": "Duplicate Vendor Detection",
        "result": "PASS",
        "is_confirmed_duplicate": False,
        "is_possible_duplicate": False,
        "explanation": "No duplicate vendor records or conflicting active applications were found.",
        "evidence": "Checked active vendor directory and application queue.",
        "suggested_action": "None.",
    }
