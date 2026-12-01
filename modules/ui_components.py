"""
Reusable enterprise SaaS UI components for VendorFlow AI.
"""

from __future__ import annotations

import html
import os
from datetime import datetime
from typing import Any, Dict

import streamlit as st

from config import BASE_DIR


@st.cache_data(show_spinner=False)
def _read_css_cached() -> str:
    css_path = os.path.join(BASE_DIR, "assets", "styles.css")
    if os.path.exists(css_path):
        with open(css_path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def load_css() -> None:
    css = _read_css_cached()
    if css:
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def status_badge(status: str) -> str:
    s = str(status or "").upper()
    if s in ("APPROVED", "PASS", "COMPLETED", "EXTRACTED", "UPLOADED", "CONFIGURED", "CONNECTED") or s.startswith("APPROVED:"):
        cls = "vf-badge-green"
    elif s in ("PENDING", "WARNING", "MANUAL_REVIEW", "REQUIRES REVIEW", "PROCESSING", "PENDING REVIEW", "MISSING") or s.startswith("PENDING:"):
        cls = "vf-badge-amber"
    elif s in ("REJECTED", "FAIL", "FAILED", "UNREADABLE", "NOT PROVIDED", "INVALID", "NOT CONFIGURED") or s.startswith("REJECTED:"):
        cls = "vf-badge-red"
    elif s in ("SUBMITTED", "INFO", "CLASSIFIED", "IMAGE READY") or s.startswith("TOTAL"):
        cls = "vf-badge-blue"
    else:
        cls = "vf-badge-gray"
    return f'<span class="vf-badge {cls}">{html.escape(str(status))}</span>'


def render_page_header(title: str, subtitle: str, pending_count: int = 0) -> None:
    today_str = datetime.now().strftime("%b %d, %Y")
    notif_html = (
        f'<span class="vf-badge vf-badge-amber">{pending_count} Pending Review</span>'
        if pending_count > 0
        else '<span class="vf-badge vf-badge-green">All Clear</span>'
    )
    st.markdown(
        f"""
        <div class="vf-header">
            <div>
                <h1>{html.escape(title)}</h1>
                <p>{html.escape(subtitle)}</p>
            </div>
            <div class="vf-header-meta">
                <div>{notif_html}</div>
                <div style="margin-top:0.35rem; color:#64748B;">{today_str}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(label: str, value: Any, subtext: str = "", accent: str = "blue") -> None:
    accent_cls = f"vf-kpi-{accent}" if accent in ("blue", "green", "amber", "red", "indigo", "slate") else "vf-kpi-blue"
    st.markdown(
        f"""
        <div class="vf-kpi {accent_cls}">
            <div class="vf-kpi-label">{html.escape(label)}</div>
            <div class="vf-kpi-val">{html.escape(str(value))}</div>
            <div class="vf-kpi-sub">{html.escape(subtext)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_decision_banner(status: str, reason: str, application_id: str) -> None:
    s = str(status or "DRAFT").upper()
    cls = f"vf-decision-{s}" if s in ("APPROVED", "PENDING", "REJECTED", "DRAFT") else "vf-decision-DRAFT"
    icon = {"APPROVED": "✅", "PENDING": "⏳", "REJECTED": "❌", "DRAFT": "📝"}.get(s, "📝")
    st.markdown(
        f"""
        <div class="vf-decision {cls}">
            <div style="display:flex; justify-content:space-between; align-items:center;">
                <strong style="font-size:1.08rem;">{icon} Status: {html.escape(s)}</strong>
                <span style="font-size:0.82rem; font-weight:600; color:#475569;">ID: {html.escape(application_id)}</span>
            </div>
            <p style="margin:0.4rem 0 0 0; font-size:0.9rem; color:#334155;">{html.escape(reason or 'No decision summary recorded.')}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_timeline_stage(stage: Dict[str, Any]) -> None:
    st_status = str(stage.get("status", "Waiting"))
    badge = status_badge(st_status)
    num = stage.get("stage_number", "")
    name = html.escape(str(stage.get("stage_name", "")))
    dur = stage.get("duration_ms", 0.0)
    icon = {"Completed": "✅", "Failed": "❌", "Requires Review": "⚠️", "Processing": "⏳"}.get(st_status, "○")
    stage_cls = f"vf-stage-{st_status.replace(' ', '')}"

    st.markdown(
        f"""
        <div class="vf-stage {stage_cls}">
            <div class="vf-stage-left">{icon}&nbsp;&nbsp;{num}. {name}</div>
            <div class="vf-stage-right">
                <span>{dur} ms</span>
                {badge}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    err = stage.get("error_message", "")
    if err:
        st.caption(f"Note: {err}")
