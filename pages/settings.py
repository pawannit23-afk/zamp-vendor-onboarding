"""
Platform Settings Page.
Manages company profile, required document rules, Step 3 authenticity mode,
AI connection configuration, and SQLite database persistence.
"""

from __future__ import annotations

import os

import streamlit as st

from config import (
    APP_NAME,
    APP_VERSION,
    BASE_DIR,
    DB_PATH,
    DOCUMENT_SLOTS,
    SUPPORTED_COUNTRIES,
    VENDOR_CATEGORIES,
    get_gemini_api_key,
    get_groq_api_key,
)
from database import get_connection, get_setting, save_setting
from modules.data_cache import get_apps_cached
from modules.seed_data import seed_initial_sample_data_if_empty
from modules.ui_components import engine_tag, render_page_header, status_badge


def _sync_secrets_file(groq_key: str = "", gemini_key: str = "") -> None:
    secrets_path = os.path.join(BASE_DIR, ".streamlit", "secrets.toml")
    lines = []
    if groq_key:
        lines.append(f'GROQ_API_KEY = "{groq_key}"\n')
        os.environ["GROQ_API_KEY"] = groq_key
    else:
        os.environ.pop("GROQ_API_KEY", None)

    if gemini_key and not gemini_key.startswith("gsk_"):
        lines.append(f'GEMINI_API_KEY = "{gemini_key}"\n')
        os.environ["GEMINI_API_KEY"] = gemini_key
    else:
        os.environ.pop("GEMINI_API_KEY", None)

    try:
        os.makedirs(os.path.dirname(secrets_path), exist_ok=True)
        with open(secrets_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
    except Exception:
        pass


def render_settings() -> None:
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
            st.markdown(f"**Company Profile & Rules** &nbsp;{engine_tag('Rule Engine')}", unsafe_allow_html=True)
            st.divider()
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
            st.markdown(f"**Document Authenticity Check (Step 3)** &nbsp;{engine_tag('Compliance')}", unsafe_allow_html=True)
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
            if st.button("Save Authenticity Settings", key="save_auth_settings_btn"):
                save_setting("verification_mode", sel_mode)
                save_setting("registry_provider", sel_prov)
                save_setting("registry_api_key", reg_key.strip())
                st.success(f"Authenticity verification mode set to: {sel_mode}")

        with st.container(border=True):
            st.markdown("**Supported Jurisdictions & Categories**")
            st.write("**Countries:**", ", ".join(SUPPORTED_COUNTRIES))
            st.write("**Categories:**", ", ".join(VENDOR_CATEGORIES))

    # ---- RIGHT COLUMN: AI & DATABASE ----
    with c2:
        with st.container(border=True):
            st.markdown(f"**AI Document Extraction Engine** &nbsp;{engine_tag('AI Vision')}", unsafe_allow_html=True)
            st.caption(
                "Get a free Groq API key at [console.groq.com](https://console.groq.com) "
                "or optionally configure Google Gemini."
            )

            current_groq = get_groq_api_key()
            current_gemini = get_gemini_api_key()

            saved_groq = current_groq or str(get_setting("groq_api_key", "")).strip() or str(st.session_state.get("runtime_groq_api_key", "")).strip()
            saved_gemini = current_gemini or str(get_setting("gemini_api_key", "")).strip() or str(st.session_state.get("runtime_gemini_api_key", "")).strip()

            groq_input = st.text_input(
                "Groq API Key (Free tier, starts with gsk_)",
                value=saved_groq,
                type="password",
                placeholder="gsk_...",
                key="set_runtime_groq_key",
            )
            st.session_state["runtime_groq_api_key"] = groq_input.strip()
            if groq_input.strip() and groq_input.strip() != str(get_setting("groq_api_key", "")).strip():
                save_setting("groq_api_key", groq_input.strip())
                _sync_secrets_file(groq_key=groq_input.strip(), gemini_key=saved_gemini)

            gemini_input = st.text_input(
                "Gemini API Key (Optional)",
                value=saved_gemini,
                type="password",
                placeholder="Paste key for this session...",
                key="set_runtime_key",
            )
            st.session_state["runtime_gemini_api_key"] = gemini_input.strip()
            if gemini_input.strip() and gemini_input.strip() != str(get_setting("gemini_api_key", "")).strip():
                save_setting("gemini_api_key", gemini_input.strip())
                _sync_secrets_file(groq_key=groq_input.strip() or saved_groq, gemini_key=gemini_input.strip())

            if gemini_input.strip().startswith("gsk_") and not groq_input.strip():
                st.session_state["runtime_groq_api_key"] = gemini_input.strip()
                save_setting("groq_api_key", gemini_input.strip())
                _sync_secrets_file(groq_key=gemini_input.strip(), gemini_key="")

            has_groq = bool(get_groq_api_key())
            has_gem = bool(get_gemini_api_key())
            col_g, col_m = st.columns(2)
            with col_g:
                st.markdown(
                    f"Groq AI: {status_badge('Configured' if has_groq else 'Not Configured')}",
                    unsafe_allow_html=True,
                )
            with col_m:
                st.markdown(
                    f"Gemini: {status_badge('Configured' if has_gem else 'Not Configured')}",
                    unsafe_allow_html=True,
                )

            st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
            b_test, b_clear = st.columns([2, 1])
            with b_test:
                if st.button("Test AI Connection", type="primary", width="stretch", key="test_gemini_btn"):
                    active_groq = groq_input.strip() or saved_groq or get_groq_api_key()
                    active_gemini = gemini_input.strip() or saved_gemini or get_gemini_api_key()
                    if active_groq:
                        save_setting("groq_api_key", active_groq)
                        st.session_state["runtime_groq_api_key"] = active_groq
                    if active_gemini:
                        save_setting("gemini_api_key", active_gemini)
                        st.session_state["runtime_gemini_api_key"] = active_gemini

                    _sync_secrets_file(groq_key=active_groq, gemini_key=active_gemini)

                    with st.spinner("Testing AI connection..."):
                        from modules.gemini_extractor import check_gemini_connection
                        result = check_gemini_connection()
                    if result["connected"]:
                        st.success(result["message"])
                    else:
                        st.warning(result["message"])
            with b_clear:
                if st.button("Clear Keys", width="stretch", key="clear_keys_btn"):
                    save_setting("groq_api_key", "")
                    save_setting("gemini_api_key", "")
                    st.session_state["runtime_groq_api_key"] = ""
                    st.session_state["runtime_gemini_api_key"] = ""
                    st.session_state["set_runtime_groq_key"] = ""
                    st.session_state["set_runtime_key"] = ""
                    _sync_secrets_file("", "")
                    st.rerun()

        with st.container(border=True):
            st.markdown(f"**SQLite Persistence & System Info** &nbsp;{engine_tag('DB Check')}", unsafe_allow_html=True)
            st.divider()
            db_exists = os.path.exists(DB_PATH)
            db_size_kb = round(os.path.getsize(DB_PATH) / 1024, 1) if db_exists else 0
            st.markdown(
                f"SQLite Storage: {status_badge('Connected' if db_exists else 'Missing')} &nbsp;·&nbsp; "
                f"<span class='vf-mono' style='font-size:0.8rem;'>{db_size_kb} KB</span> &nbsp;·&nbsp; "
                f"**{APP_NAME}** <span class='vf-mono'>v{APP_VERSION}</span>",
                unsafe_allow_html=True,
            )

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
