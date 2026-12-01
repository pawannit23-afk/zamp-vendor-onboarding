"""
VendorFlow AI — Intelligent Vendor Onboarding & Verification Platform.
Main Streamlit application shell, categorized navigation sidebar, and lazy page routing.
"""

from __future__ import annotations

import os
import streamlit as st

from config import (
    APP_NAME,
    APP_SUBTITLE,
    APP_VERSION,
    DB_PATH,
    get_gemini_api_key,
    get_groq_api_key,
)
from database import init_db
from modules.seed_data import seed_initial_sample_data_if_empty
from modules.ui_components import load_css, status_badge

st.set_page_config(
    page_title=f"{APP_NAME} | {APP_SUBTITLE}",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource(show_spinner=False)
def _bootstrap_platform() -> bool:
    init_db()
    seed_initial_sample_data_if_empty()
    return True


load_css()
_bootstrap_platform()

NAV_SECTIONS = [
    (
        "Operations",
        [
            ("Dashboard", "📊  Dashboard"),
            ("New Application", "➕  New Application"),
            ("Applications", "📋  Applications"),
        ],
    ),
    (
        "Records & Insights",
        [
            ("Vendor Directory", "🏢  Vendor Directory"),
            ("Analytics", "📈  Analytics"),
        ],
    ),
    (
        "System",
        [
            ("Settings", "⚙️  Settings"),
        ],
    ),
]

if "current_page" not in st.session_state:
    st.session_state["current_page"] = "Dashboard"


def _set_page(page_key: str) -> None:
    st.session_state["current_page"] = page_key


# ---------------- LEFT SIDEBAR ----------------
with st.sidebar:
    st.markdown(
        f"""
        <div class="vf-brand">
            <div class="vf-brand-row">
                <div class="vf-brand-logo">VF</div>
                <div>
                    <p class="vf-brand-title">{APP_NAME}</p>
                    <p class="vf-brand-sub">{APP_SUBTITLE}</p>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for section_title, items in NAV_SECTIONS:
        st.markdown(f'<div class="vf-nav-section">{section_title}</div>', unsafe_allow_html=True)
        for key, label in items:
            is_active = st.session_state["current_page"] == key
            st.button(
                label,
                type="primary" if is_active else "secondary",
                width="stretch",
                key=f"nav_{key}",
                on_click=_set_page,
                args=(key,),
            )

    st.markdown("<div style='height:1.25rem;'></div>", unsafe_allow_html=True)

    # Compact System Status Widget
    db_ok = os.path.exists(DB_PATH)
    ai_ok = bool(get_groq_api_key() or get_gemini_api_key())
    db_pill = status_badge("Connected" if db_ok else "Missing")
    ai_pill = status_badge("Active" if ai_ok else "Rule Fallback")

    st.markdown(
        f"""
        <div class="vf-sys-widget">
            <div class="vf-sys-title">System Status</div>
            <div class="vf-sys-row">
                <span>SQLite DB</span>
                {db_pill}
            </div>
            <div class="vf-sys-row">
                <span>AI Engine</span>
                {ai_pill}
            </div>
            <div style="font-size:0.7rem; color:#64748B; margin-top:0.45rem; border-top:1px solid #E2E8F0; padding-top:0.4rem;">
                Role: Procurement Officer · <span class="vf-mono">v{APP_VERSION}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# ---------------- LAZY PAGE ROUTING ----------------
page = st.session_state["current_page"]

if page == "Dashboard":
    from pages.dashboard import render_dashboard
    render_dashboard()
elif page == "New Application":
    from pages.new_application import render_new_application
    render_new_application()
elif page == "Applications":
    from pages.application_review import render_application_review
    render_application_review()
elif page == "Vendor Directory":
    from pages.vendor_database import render_vendor_database
    render_vendor_database()
elif page == "Analytics":
    from pages.analytics import render_analytics
    render_analytics()
elif page == "Settings":
    from pages.settings import render_settings
    render_settings()
else:
    from pages.dashboard import render_dashboard
    render_dashboard()
