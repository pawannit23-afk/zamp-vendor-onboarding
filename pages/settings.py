"""
Platform Settings Page.
Manages company profile, required document rules, Step 3 authenticity mode,
runtime/env/secret AI connection configuration, and SQLite database persistence.
Restricted strictly to Admin role.
"""

from __future__ import annotations

import html
import os

import streamlit as st

from config import (
    APP_NAME,
    APP_VERSION,
    DB_PATH,
    DOCUMENT_SLOTS,
    OCR_DPI,
    OCR_ENABLED,
    OCR_LANGUAGE,
    OCR_MAX_PAGES,
    SUPPORTED_COUNTRIES,
    VENDOR_CATEGORIES,
    get_gemini_api_key,
    get_groq_api_key,
)
from database import get_connection, get_setting, is_postgres_enabled, save_setting
from modules.data_cache import get_apps_cached
from modules.document_processor import get_ocr_engine_diagnostics
from modules.seed_data import seed_initial_sample_data_if_empty
from modules.storage_manager import check_storage_health
from modules.ui_components import engine_tag, render_page_header, status_badge


def _clear_session_keys() -> None:
    st.session_state.pop("runtime_groq_api_key", None)
    st.session_state.pop("runtime_gemini_api_key", None)
    st.session_state["set_runtime_groq_key"] = ""
    st.session_state["set_runtime_key"] = ""


def _resolve_key_source(env_var: str, session_key: str, widget_key: str) -> str:
    """Returns the non-secret source label of an API key without reading SQLite."""
    if os.getenv(env_var, "").strip():
        return "Environment Variable"
    try:
        if env_var in st.secrets and str(st.secrets[env_var]).strip():
            return "Streamlit Secrets"
    except Exception:
        pass
    if str(st.session_state.get(session_key, "")).strip() or str(st.session_state.get(widget_key, "")).strip():
        return "Session Runtime"
    return "Not Configured"


def render_settings() -> None:
    if st.session_state.get("user_role") != "Admin":
        st.html(
            """
            <div style="background:#FFFFFF; border:1px solid #FECACA; border-left:4px solid #DC2626;
                 border-radius:12px; padding:1.5rem 1.75rem; margin-top:1rem;
                 box-shadow:0 1px 3px rgba(15, 23, 42, 0.05);">
                <div style="display:flex; align-items:center; gap:0.6rem; margin-bottom:0.45rem;">
                    <span style="font-size:1.2rem;">🔒</span>
                    <h3 style="margin:0; font-size:1.1rem; font-weight:700; color:#991B1B;">Admin access required</h3>
                </div>
                <p style="margin:0; font-size:0.9rem; color:#475569; line-height:1.5;">
                    Only users signed in with the <strong>Admin</strong> role can view or edit Platform Settings,
                    compliance document policies, AI provider credentials, or database controls.
                </p>
            </div>
            """
        )
        return

    pending_cnt = sum(1 for a in get_apps_cached() if a["status"] == "PENDING")
    render_page_header(
        "Platform Settings",
        "Configure compliance policies, Step 3 authenticity registries, AI providers, and database persistence.",
        pending_count=pending_cnt,
    )

    c1, c2 = st.columns(2)

    # ---- LEFT COLUMN: POLICY & AUTHENTICITY SETTINGS ----
    with c1:
        with st.container(border=True):
            st.html(
                f"<div style='display:inline-flex; align-items:center; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.35rem;'>"
                f"<strong style='font-size:0.98rem; color:#0F172A;'>Company Profile &amp; Rules</strong>{engine_tag('Rule Engine')}</div>"
            )
            comp_name = st.text_input(
                "Organization Name",
                value=str(get_setting("company_name", "Acme Enterprise Procurement")),
                key="set_comp",
            )
            req_india = st.multiselect(
                "Required Documents for India",
                list(DOCUMENT_SLOTS.keys()),
                default=get_setting("required_docs_india", ["gst_certificate", "pan_document", "bank_proof"]),
                format_func=lambda k: DOCUMENT_SLOTS[k]["label"],
                key="set_req_india",
            )
            strict_dup = st.checkbox(
                "Reject confirmed duplicate GSTIN/PAN automatically",
                value=bool(get_setting("strict_duplicate_rejection", True)),
                key="set_strict_dup",
            )
            req_incorp = st.checkbox(
                "Require Certificate of Incorporation for all applications",
                value=bool(get_setting("require_incorporation_for_corp", False)),
                key="set_req_incorp",
            )
            if st.button("Save Policy Settings", type="primary", key="save_settings_btn"):
                save_setting("company_name", comp_name)
                save_setting("required_docs_india", req_india)
                save_setting("strict_duplicate_rejection", strict_dup)
                save_setting("require_incorporation_for_corp", req_incorp)
                st.success("Policy settings saved.")

        with st.container(border=True):
            st.html(
                f"<div style='display:inline-flex; align-items:center; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.15rem;'>"
                f"<strong style='font-size:0.98rem; color:#0F172A;'>Document Authenticity Check (Step 3)</strong>{engine_tag('Compliance')}</div>"
            )
            st.caption("Toggle between Sandbox simulation or a Live Government/Bank API gateway.")
            modes = ["Sandbox (Simulated)", "Live API"]
            curr_mode = str(get_setting("verification_mode", "Sandbox (Simulated)"))
            sel_mode = st.selectbox(
                "Verification Mode",
                modes,
                index=modes.index(curr_mode) if curr_mode in modes else 0,
                key="set_verif_mode",
            )
            providers = ["Sandbox.co.in", "Decentro", "Cashfree", "Karza"]
            curr_prov = str(get_setting("registry_provider", "Sandbox.co.in"))
            sel_prov = st.selectbox(
                "API Provider (for Live Mode)",
                providers,
                index=providers.index(curr_prov) if curr_prov in providers else 0,
                key="set_reg_provider",
                disabled=(sel_mode == "Sandbox (Simulated)"),
            )
            reg_key = st.text_input(
                "Live Registry API Key (Optional)",
                value=str(get_setting("registry_api_key", "")),
                type="password",
                placeholder="Paste live provider key when ready...",
                key="set_reg_key",
                disabled=(sel_mode == "Sandbox (Simulated)"),
            )
            if st.button("Save Authenticity Settings", type="primary", key="save_auth_settings_btn"):
                save_setting("verification_mode", sel_mode)
                save_setting("registry_provider", sel_prov)
                save_setting("registry_api_key", reg_key.strip())
                st.success(f"Authenticity verification mode set to: {sel_mode}")

    # ---- RIGHT COLUMN: AI, DATABASE & REFERENCE ----
    with c2:
        with st.container(border=True):
            st.html(
                f"<div style='display:inline-flex; align-items:center; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.15rem;'>"
                f"<strong style='font-size:0.98rem; color:#0F172A;'>AI Document Extraction Engine</strong>{engine_tag('AI Vision')}</div>"
            )
            st.caption(
                "API keys are resolved exclusively from environment variables, Streamlit secrets, or "
                "ephemeral session memory — never stored in SQLite."
            )

            groq_source = _resolve_key_source("GROQ_API_KEY", "runtime_groq_api_key", "set_runtime_groq_key")
            gemini_source = _resolve_key_source("GEMINI_API_KEY", "runtime_gemini_api_key", "set_runtime_key")

            groq_input = st.text_input(
                "Groq API Key (Session Runtime Override, starts with gsk_)",
                value=str(st.session_state.get("runtime_groq_api_key", "")),
                type="password",
                placeholder="gsk_... (or set GROQ_API_KEY in env / secrets)",
                key="set_runtime_groq_key",
            )
            if groq_input.strip():
                st.session_state["runtime_groq_api_key"] = groq_input.strip()
            else:
                st.session_state.pop("runtime_groq_api_key", None)

            gemini_input = st.text_input(
                "Gemini API Key (Session Runtime Override, Optional)",
                value=str(st.session_state.get("runtime_gemini_api_key", "")),
                type="password",
                placeholder="Paste key for this session (or set GEMINI_API_KEY in env / secrets)",
                key="set_runtime_key",
            )
            if gemini_input.strip().startswith("gsk_") and not groq_input.strip():
                st.session_state["runtime_groq_api_key"] = gemini_input.strip()
                st.session_state.pop("runtime_gemini_api_key", None)
            elif gemini_input.strip():
                st.session_state["runtime_gemini_api_key"] = gemini_input.strip()
            else:
                st.session_state.pop("runtime_gemini_api_key", None)

            groq_source = _resolve_key_source("GROQ_API_KEY", "runtime_groq_api_key", "set_runtime_groq_key")
            gemini_source = _resolve_key_source("GEMINI_API_KEY", "runtime_gemini_api_key", "set_runtime_key")
            has_groq = bool(get_groq_api_key())
            has_gem = bool(get_gemini_api_key())

            col_g, col_m = st.columns(2)
            with col_g:
                st.html(
                    f"""
                    <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:0.55rem 0.7rem;">
                        <div style="font-size:0.78rem; font-weight:600; color:#0F172A; margin-bottom:0.25rem;">
                            Groq AI &nbsp;{status_badge('Configured' if has_groq else 'Not Configured')}
                        </div>
                        <div style="font-size:0.72rem; color:#64748B;">
                            Source: <span class="vf-mono">{html.escape(groq_source)}</span>
                        </div>
                    </div>
                    """
                )
            with col_m:
                st.html(
                    f"""
                    <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:0.55rem 0.7rem;">
                        <div style="font-size:0.78rem; font-weight:600; color:#0F172A; margin-bottom:0.25rem;">
                            Gemini &nbsp;{status_badge('Configured' if has_gem else 'Not Configured')}
                        </div>
                        <div style="font-size:0.72rem; color:#64748B;">
                            Source: <span class="vf-mono">{html.escape(gemini_source)}</span>
                        </div>
                    </div>
                    """
                )

            st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
            b_test, b_clear = st.columns([1.8, 1.0])
            with b_test:
                if st.button("Test AI", type="primary", width="stretch", key="test_gemini_btn"):
                    with st.spinner("Testing AI connection..."):
                        from modules.gemini_extractor import check_gemini_connection
                        result = check_gemini_connection()
                    if result["connected"]:
                        st.success(result["message"])
                    else:
                        st.warning(result["message"])
            with b_clear:
                st.button(
                    "Clear",
                    width="stretch",
                    key="clear_keys_btn",
                    on_click=_clear_session_keys,
                )

        with st.container(border=True):
            st.html(
                f"<div style='display:inline-flex; align-items:center; gap:0.5rem; flex-wrap:wrap; margin-bottom:0.35rem;'>"
                f"<strong style='font-size:0.98rem; color:#0F172A;'>Database, Storage &amp; OCR Health</strong>{engine_tag('System Check')}</div>"
            )
            pg_active = is_postgres_enabled()
            db_exists = os.path.exists(DB_PATH)
            db_size_kb = round(os.path.getsize(DB_PATH) / 1024, 1) if db_exists else 0
            db_lbl = "PostgreSQL (DATABASE_URL)" if pg_active else f"SQLite ({db_size_kb} KB)"
            st.markdown(
                f"Database: {status_badge('Connected' if (pg_active or db_exists) else 'Missing')} &nbsp;·&nbsp; "
                f"<span class='vf-mono' style='font-size:0.8rem;'>{html.escape(db_lbl)}</span> &nbsp;·&nbsp; "
                f"**{APP_NAME}** <span class='vf-mono'>v{APP_VERSION}</span>",
                unsafe_allow_html=True,
            )

            storage_health = check_storage_health()
            st_healthy = bool(storage_health.get("healthy"))
            st_prov = str(storage_health.get("active_provider") or storage_health.get("provider") or "unknown")
            st.markdown(
                f"Private Storage: {status_badge('Connected' if st_healthy else 'Failed')} &nbsp;·&nbsp; "
                f"<span class='vf-mono' style='font-size:0.8rem;'>{html.escape(st_prov)}</span>",
                unsafe_allow_html=True,
            )
            st.caption(str(storage_health.get("message") or ""))

            ocr_diag = get_ocr_engine_diagnostics()
            if not OCR_ENABLED:
                ocr_badge = status_badge("Disabled")
            elif ocr_diag.get("available"):
                ocr_badge = status_badge("Connected")
            elif ocr_diag.get("error_category") in ("missing_dependency", "init_error"):
                ocr_badge = status_badge("Failed")
            else:
                ocr_badge = status_badge("Ready")
            st.markdown(
                f"Hybrid OCR Engine: {ocr_badge} &nbsp;·&nbsp; "
                f"<span class='vf-mono' style='font-size:0.8rem;'>{html.escape(str(ocr_diag.get('engine', 'uninitialized')))} "
                f"({OCR_DPI} DPI · max {OCR_MAX_PAGES}p · {OCR_LANGUAGE})</span>",
                unsafe_allow_html=True,
            )
            if ocr_diag.get("error_message"):
                st.caption(str(ocr_diag["error_message"]))

            confirm_reset = st.checkbox(
                "Confirm reset — clears all submissions and restores sample data",
                key="confirm_db_reset",
            )
            if st.button("Reset Database to Sample State", key="reset_db_btn"):
                if not confirm_reset:
                    st.error("Please check the confirmation box first.")
                else:
                    with get_connection() as conn:
                        conn.executescript(
                            """
                            DELETE FROM decision_history;
                            DELETE FROM processing_logs;
                            DELETE FROM validation_results;
                            DELETE FROM uploaded_documents;
                            DELETE FROM vendor_applications;
                            DELETE FROM vendors;
                            """
                        )
                    seed_initial_sample_data_if_empty()
                    st.cache_data.clear()
                    st.session_state.pop("selected_application_id", None)
                    st.success("Database reset and sample data restored.")
                    st.rerun()

        with st.container(border=True):
            st.markdown("**Supported Jurisdictions & Categories**")
            st.write("**Countries:**", ", ".join(SUPPORTED_COUNTRIES))
            st.write("**Categories:**", ", ".join(VENDOR_CATEGORIES))
