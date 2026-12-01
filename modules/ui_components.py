"""
Reusable Executive B2B FinTech SaaS UI Component Library for VendorFlow AI.
Provides design-system CSS injection, headers, KPI cards, semantic status dot pills,
verification engine tags, risk score meters, side-by-side evidence tables, and timeline rows.
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

from config import BASE_DIR

@st.cache_data(show_spinner=False)
def _read_css_cached() -> str:
    css_path = os.path.join(BASE_DIR, "assets", "styles.css")
    if os.path.exists(css_path):
        with open(css_path, "r", encoding="utf-8") as f:
            # Strip blank lines and /* ... */ comments so neither st.html nor st.markdown
            # can ever terminate the <style> block prematurely on a CommonMark blank line.
            raw = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.DOTALL)
            return "\n".join(line.strip() for line in raw.splitlines() if line.strip())
    return ""


def load_css() -> None:
    """Injects cached Enterprise Light design tokens cleanly via st.html."""
    css = _read_css_cached()
    if css:
        st.html(f"<style>{css}</style>")


def status_badge(status: str) -> str:
    """Renders a semantic rounded pill badge with a status dot."""
    s = str(status or "").upper()
    if (
        s in ("APPROVED", "PASS", "COMPLETED", "EXTRACTED", "UPLOADED", "CONFIGURED", "CONNECTED", "ACTIVE")
        or s.startswith("APPROVED:")
    ):
        cls = "vf-badge-green"
    elif (
        s in ("PENDING", "WARNING", "MANUAL_REVIEW", "REQUIRES REVIEW", "PROCESSING", "PENDING REVIEW", "MISSING", "REVIEW")
        or s.startswith("PENDING:")
    ):
        cls = "vf-badge-amber"
    elif (
        s in ("REJECTED", "FLAGGED", "FAIL", "FAILED", "UNREADABLE", "NOT PROVIDED", "INVALID", "NOT CONFIGURED", "CANCELLED", "EXPIRED", "REVOKED")
        or s.startswith("REJECTED:")
    ):
        cls = "vf-badge-red"
    elif s in ("SUBMITTED", "INFO", "CLASSIFIED", "IMAGE READY", "USED") or s.startswith("TOTAL"):
        cls = "vf-badge-blue"
    else:
        cls = "vf-badge-gray"
    return (
        f'<span class="vf-badge {cls}">'
        f'<span class="vf-badge-dot"></span>'
        f"{html.escape(str(status))}"
        f"</span>"
    )


def render_role_badge(role: str) -> str:
    """Renders a compact sidebar Admin / Reviewer / Vendor role badge."""
    raw = str(role or "Reviewer").strip()
    rl = raw.lower()
    if "admin" in rl:
        cls = "vf-role-badge-admin"
    elif "vendor" in rl or "applicant" in rl or "portal" in rl:
        cls = "vf-role-badge-vendor"
    else:
        cls = "vf-role-badge-reviewer"
    return (
        f'<span class="vf-role-badge {cls}">'
        f'<span class="vf-role-badge-dot"></span>'
        f"{html.escape(raw or 'Reviewer')}"
        f"</span>"
    )


def engine_tag(tag_name: str) -> str:
    """Renders a compact monospace verification engine pill tag."""
    t = str(tag_name or "Rule Engine").strip("[] ")
    tl = t.lower()
    if "ai" in tl or "vision" in tl:
        cls = "vf-eng-ai"
    elif "db" in tl or "database" in tl:
        cls = "vf-eng-db"
    elif "compliance" in tl or "registry" in tl or "auth" in tl:
        cls = "vf-eng-compliance"
    else:
        cls = "vf-eng-rule"
    return f'<span class="vf-engine-tag {cls}">[{html.escape(t)}]</span>'


def get_stage_engine_tag(stage_name: str) -> str:
    """Maps a pipeline stage name to its primary verification engine tag."""
    n = str(stage_name or "").lower()
    if "ai" in n or "document processing" in n or "classification" in n:
        return "AI Vision"
    if "duplicate" in n or "database" in n or "received" in n:
        return "DB Check"
    if "authenticity" in n or "tax" in n or "banking" in n:
        return "Compliance"
    return "Rule Engine"


def compute_risk_score(validations: List[Dict[str, Any]], status: str = "PENDING") -> int:
    """Computes a deterministic 0–100 Risk Score from verification outcomes."""
    st_upper = str(status or "").upper()
    if not validations:
        return 10 if st_upper == "APPROVED" else (85 if st_upper == "REJECTED" else 40)

    fails = sum(1 for v in validations if v.get("result") == "FAIL")
    reviews = sum(1 for v in validations if v.get("result") in ("MANUAL_REVIEW", "WARNING"))
    score = fails * 35 + reviews * 22
    if st_upper == "REJECTED":
        score = max(score, 75)
    elif st_upper == "PENDING":
        score = max(score, 32)
    elif st_upper == "APPROVED" and fails == 0 and reviews == 0:
        score = 4
    return min(100, max(0, score))


def render_page_header(title: str, subtitle: str, pending_count: int = 0) -> None:
    """Renders the crisp enterprise page header with operational subtitle and bottom divider."""
    today_str = datetime.now().strftime("%b %d, %Y")
    notif_html = (
        status_badge(f"Pending: {pending_count}")
        if pending_count > 0
        else status_badge("All Clear")
    )
    st.html(
        f"""
        <div class="vf-page-header">
            <div>
                <h1>{html.escape(title)}</h1>
                <p>{html.escape(subtitle)}</p>
            </div>
            <div class="vf-page-header-right">
                {notif_html}
                <span class="vf-mono" style="font-size:0.75rem; color:#64748B;">{today_str}</span>
            </div>
        </div>
        """
    )


def render_kpi_card(
    label: str,
    value: Any,
    subtext: str = "",
    accent: str = "blue",
    delta: str = "",
) -> None:
    """Renders an executive KPI metric card with uppercase label, bold value, and delta pill."""
    accent_cls = (
        f"vf-kpi-{accent}"
        if accent in ("blue", "green", "amber", "red", "indigo", "slate")
        else "vf-kpi-blue"
    )
    pill_text = delta or subtext
    pill_html = f'<span class="vf-kpi-delta">{html.escape(pill_text)}</span>' if pill_text else ""
    st.html(
        f"""
        <div class="vf-kpi {accent_cls}">
            <div class="vf-kpi-top">
                <span class="vf-kpi-label">{html.escape(label)}</span>
                <span class="vf-kpi-dot"></span>
            </div>
            <div class="vf-kpi-val">{html.escape(str(value))}</div>
            {pill_html}
        </div>
        """
    )


def render_decision_banner(status: str, reason: str, application_id: str) -> None:
    s = str(status or "DRAFT").upper()
    cls = f"vf-decision-{s}" if s in ("APPROVED", "PENDING", "REJECTED", "DRAFT") else "vf-decision-DRAFT"
    st.html(
        f"""
        <div class="vf-decision {cls}">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem; flex-wrap:wrap;">
                {status_badge(s)}
                <span class="vf-mono" style="font-size:0.78rem; font-weight:600; color:#475569;">{html.escape(application_id)}</span>
            </div>
            <p style="margin:0.5rem 0 0 0; font-size:0.86rem; color:#334155;">{html.escape(reason or 'No decision summary recorded.')}</p>
        </div>
        """
    )


def render_risk_meter(risk_score: int) -> None:
    """Renders a visual 0-100 risk score progress meter with monospace indicator."""
    score = max(0, min(100, int(risk_score)))
    if score <= 25:
        color = "#16A34A"
        tier = "Low Risk"
        badge = status_badge("LOW RISK")
    elif score <= 60:
        color = "#D97706"
        tier = "Medium Risk"
        badge = status_badge("REVIEW")
    else:
        color = "#DC2626"
        tier = "High Risk"
        badge = status_badge("FLAGGED")

    st.html(
        f"""
        <div class="vf-risk-box">
            <div class="vf-risk-hdr">
                <span style="font-size:0.75rem; font-weight:700; text-transform:uppercase; letter-spacing:0.05em; color:#64748B;">Risk Score</span>
                <div style="display:flex; align-items:center; gap:0.45rem; white-space:nowrap;">
                    <span class="vf-mono" style="font-size:0.86rem; font-weight:700; color:#0F172A; white-space:nowrap;">{score} / 100</span>
                    {badge}
                </div>
            </div>
            <div class="vf-risk-track">
                <div class="vf-risk-fill" style="width:{score}%; background:{color};"></div>
            </div>
            <div style="font-size:0.72rem; color:#64748B; margin-top:0.35rem;">{tier} · Deterministic rule & authenticity assessment</div>
        </div>
        """
    )


def _extract_doc_evidence(docs: List[Dict[str, Any]], ai_fields: Dict[str, Any]) -> Dict[str, str]:
    """Extracts verifiable values from AI extraction JSON or raw uploaded document text."""
    combined_text = "\n".join(str(d.get("extracted_text") or "") for d in docs)
    out: Dict[str, str] = {}

    def _ai_val(k: str) -> str:
        info = ai_fields.get(k)
        if isinstance(info, dict) and info.get("value"):
            return str(info["value"]).strip()
        return ""

    out["legal_name"] = _ai_val("legal_name")
    out["gstin"] = _ai_val("gstin")
    out["pan"] = _ai_val("pan")
    out["account_holder_name"] = _ai_val("bank_account_holder") or _ai_val("account_holder_name")
    out["ifsc_code"] = _ai_val("ifsc_code")

    if not out["gstin"] and combined_text:
        m = re.search(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", combined_text)
        if m:
            out["gstin"] = m.group(0)
    if not out["pan"] and combined_text:
        m = re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", combined_text)
        if m:
            out["pan"] = m.group(0)
    if not out["ifsc_code"] and combined_text:
        m = re.search(r"\b[A-Z]{4}0[A-Z0-9]{6}\b", combined_text)
        if m:
            out["ifsc_code"] = m.group(0)
    return out


def render_evidence_table(
    app_row: Dict[str, Any],
    docs: List[Dict[str, Any]],
    validations: List[Dict[str, Any]],
) -> None:
    """Renders the Side-by-Side Evidence Table comparing Form Values, Document Evidence, and Rule Results."""
    try:
        ai_json = json.loads(app_row.get("ai_extraction_json") or "{}")
    except Exception:
        ai_json = {}
    ai_fields = ai_json.get("fields", {}) if isinstance(ai_json, dict) else {}
    doc_vals = _extract_doc_evidence(docs, ai_fields)

    def _find_val(substr: str) -> Dict[str, str]:
        for v in validations:
            if substr.lower() in v.get("validation_name", "").lower():
                return v
        return {"result": "PASS", "explanation": "Verified"}

    gst_v = _find_val("GSTIN Format")
    state_v = _find_val("GST State Consistency")
    pan_v = _find_val("PAN & GSTIN Consistency")
    bank_v = _find_val("Account Name Match")
    ifsc_v = _find_val("IFSC Format")
    dup_v = _find_val("Duplicate Vendor")

    rows = [
        (
            "Legal Entity Name",
            app_row.get("legal_name") or "—",
            doc_vals.get("legal_name") or ("Matched in docs" if docs else "No docs"),
            dup_v.get("result", "PASS"),
            dup_v.get("explanation", "Checked against directory"),
            "DB Check",
        ),
        (
            "GSTIN (Tax ID)",
            f"`{app_row.get('gstin') or '—'}`",
            f"`{doc_vals.get('gstin') or 'Not extracted'}`",
            "FAIL" if "FAIL" in (gst_v["result"], state_v["result"]) else ("MANUAL_REVIEW" if "MANUAL_REVIEW" in (gst_v["result"], state_v["result"]) else "PASS"),
            state_v["explanation"] if state_v["result"] != "PASS" else gst_v["explanation"],
            "Compliance",
        ),
        (
            "PAN Identifier",
            f"`{app_row.get('pan') or '—'}`",
            f"`{doc_vals.get('pan') or 'Not extracted'}`",
            pan_v["result"],
            pan_v["explanation"],
            "Rule Engine",
        ),
        (
            "Bank Beneficiary",
            app_row.get("account_holder_name") or "—",
            doc_vals.get("account_holder_name") or "From bank proof",
            bank_v["result"],
            bank_v["explanation"],
            "Compliance",
        ),
        (
            "Bank IFSC Code",
            f"`{app_row.get('ifsc_code') or '—'}`",
            f"`{doc_vals.get('ifsc_code') or 'Not extracted'}`",
            ifsc_v["result"],
            ifsc_v["explanation"],
            "Rule Engine",
        ),
    ]

    def _fmt_cell(val: str) -> str:
        if val.startswith("`") and val.endswith("`"):
            return f'<span class="vf-mono" style="font-size:0.78rem; color:#0F172A;">{html.escape(val[1:-1])}</span>'
        return html.escape(val)

    body_html = ""
    for fld, sub_v, doc_v, res, exp, eng in rows:
        body_html += (
            "<tr>"
            f'<td style="font-weight:600; color:#0F172A;">{html.escape(fld)}<div style="margin-top:0.2rem;">{engine_tag(eng)}</div></td>'
            f"<td>{_fmt_cell(sub_v)}</td>"
            f"<td>{_fmt_cell(doc_v)}</td>"
            f"<td>{status_badge(res)}<div style='font-size:0.73rem; color:#64748B; margin-top:0.25rem;'>{html.escape(exp)}</div></td>"
            "</tr>"
        )

    st.html(
        f"""
        <div class="vf-ev-wrap">
            <table class="vf-ev-table">
                <thead>
                    <tr>
                        <th>Field Name</th>
                        <th>Submitted Form Value</th>
                        <th>Document Extracted Value</th>
                        <th>Verification Status &amp; Rule</th>
                    </tr>
                </thead>
                <tbody>{body_html}</tbody>
            </table>
        </div>
        """
    )


def render_timeline_stage(stage: Dict[str, Any]) -> None:
    st_status = str(stage.get("status", "Waiting"))
    badge = status_badge(st_status)
    num = stage.get("stage_number", "")
    num_str = f"{int(num):02d}" if str(num).isdigit() else html.escape(str(num))
    raw_name = str(stage.get("stage_name", ""))
    name = html.escape(raw_name)
    dur = float(stage.get("duration_ms", 0.0) or 0.0)
    icon = {"Completed": "✓", "Failed": "✕", "Requires Review": "!", "Processing": "⋯"}.get(st_status, "○")
    stage_cls = f"vf-stage-{st_status.replace(' ', '')}"
    eng = engine_tag(get_stage_engine_tag(raw_name))

    st.html(
        f"""
        <div class="vf-stage {stage_cls}">
            <div class="vf-stage-left">
                <span class="vf-mono" style="color:#64748B; font-size:0.78rem;">{icon} {num_str}</span>
                <span>{name}</span>
                {eng}
            </div>
            <div class="vf-stage-right">
                <span class="vf-stage-dur">{dur:.1f} ms</span>
                {badge}
            </div>
        </div>
        """
    )
    desc = stage.get("description", "")
    err = stage.get("error_message", "")
    if err:
        st.caption(f"Note: {err}")
    elif desc:
        st.caption(desc)
