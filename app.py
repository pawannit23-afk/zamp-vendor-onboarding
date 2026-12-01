"""
VendorFlow AI — Intelligent Vendor Onboarding & Verification Platform.
Main Streamlit application shell, single-pass callback navigation, and lazy page routing.
"""

from __future__ import annotations

import streamlit as st

from config import APP_NAME, APP_SUBTITLE, APP_VERSION
from database import init_db
from modules.seed_data import seed_initial_sample_data_if_empty
from modules.ui_components import load_css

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

NAV_ITEMS = [
    ("Dashboard", "📊  Dashboard"),
    ("New Application", "➕  New Application"),
    ("Applications", "📋  Applications"),
    ("Vendor Directory", "🏢  Vendor Directory"),
    ("Analytics", "📈  Analytics"),
    ("Settings", "⚙️  Settings"),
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
                <div class="vf-brand-logo">🏢</div>
                <div>
                    <p class="vf-brand-title">{APP_NAME}</p>
                    <p class="vf-brand-sub">{APP_SUBTITLE}</p>
                </div>
            </div>
            <div class="vf-live-pill">
                <span class="vf-live-dot"></span> 12-Stage Engine Online
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    for key, label in NAV_ITEMS:
        is_active = st.session_state["current_page"] == key
        st.button(
            label,
            type="primary" if is_active else "secondary",
            width="stretch",
            key=f"nav_{key}",
            on_click=_set_page,
            args=(key,),
        )

    st.markdown("<div style='height:2.5rem;'></div>", unsafe_allow_html=True)
    st.divider()

    with st.expander("Help & Support", expanded=False):
        st.caption(
            "1. **New Application** — submit a vendor or load a sample.\n"
            "2. **Applications** — inspect 3-step checks and review decisions.\n"
            "3. **Vendor Directory** — search approved vendors.\n"
            "4. **Settings** — configure AI extraction and authenticity APIs."
        )

    st.caption(f"**Role:** Procurement Officer\n\nVersion {APP_VERSION}")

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
