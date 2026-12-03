"""
VendorFlow AI — Intelligent Vendor Onboarding & Verification Platform.
Main Streamlit application shell, RBAC login/role switcher, isolated Vendor Self-Service routing,
categorized navigation sidebar, and lazy page routing.
"""

from __future__ import annotations

import html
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

# Check URL query params FIRST so Vendor Self-Service portal renders completely isolated
_raw_mode = st.query_params.get("mode")
_raw_token = st.query_params.get("token")
_mode = str(_raw_mode[0] if isinstance(_raw_mode, list) and _raw_mode else (_raw_mode or "")).strip().lower()
_token = str(_raw_token[0] if isinstance(_raw_token, list) and _raw_token else (_raw_token or "")).strip()
_is_vendor_portal = _mode == "vendor" and bool(_token)

_user_role = st.session_state.get("user_role")
_is_logged_in = _user_role in ("Admin", "Reviewer")

st.set_page_config(
    page_title=f"{APP_NAME} | {'Vendor Self-Service Portal' if _is_vendor_portal else APP_SUBTITLE}",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded" if (not _is_vendor_portal and _is_logged_in) else "collapsed",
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


def _set_page(page_key: str) -> None:
    st.session_state["current_page"] = page_key


def _login_as(role: str) -> None:
    st.session_state["user_role"] = role
    st.session_state["current_page"] = "Dashboard"


def _logout() -> None:
    st.session_state.pop("user_role", None)
    st.session_state["current_page"] = "Dashboard"


def _get_role_badge_html(role: str) -> str:
    try:
        from modules import ui_components
        fn = getattr(ui_components, "render_role_badge", None)
        if callable(fn):
            return str(fn(role))
    except Exception:
        pass
    is_admin = role == "Admin"
    bg = "#EFF6FF" if is_admin else "#F1F5F9"
    fg = "#1D4ED8" if is_admin else "#334155"
    border = "#BFDBFE" if is_admin else "#CBD5E1"
    dot = "#2563EB" if is_admin else "#64748B"
    return (
        f'<span class="vf-role-badge" style="display:inline-flex; align-items:center; gap:0.38rem; '
        f'padding:0.24rem 0.65rem; border-radius:999px; font-size:0.74rem; font-weight:600; '
        f'background:{bg}; color:{fg}; border:1px solid {border};">'
        f'<span style="width:6px; height:6px; border-radius:50%; background:{dot}; display:inline-block;"></span>'
        f"{html.escape(role)}</span>"
    )


def _render_login_screen() -> None:
    st.html("<style>section[data-testid='stSidebar'], [data-testid='collapsedControl'] {display:none !important;}</style>")

    _, center_col, _ = st.columns([0.7, 3.6, 0.7])
    with center_col:
        st.html(
            f"""
            <div class="vf-login-hero" style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:16px;
                 padding:2rem 2.25rem; margin:1.25rem 0 1.25rem 0; box-shadow:0 4px 20px rgba(15, 23, 42, 0.04); text-align:center;">
                <div style="display:inline-flex; align-items:center; justify-content:center; width:48px; height:48px;
                     border-radius:12px; background:linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%);
                     color:#FFFFFF; font-size:1.25rem; font-weight:700; margin-bottom:0.85rem;
                     box-shadow:0 4px 12px rgba(37, 99, 235, 0.25);">VF</div>
                <h1 style="margin:0; font-size:1.75rem; font-weight:700; color:#0F172A; letter-spacing:-0.025em;">
                    {html.escape(APP_NAME)}
                </h1>
                <p style="margin:0.4rem auto 0 auto; max-width:560px; font-size:0.95rem; color:#475569; line-height:1.5;">
                    {html.escape(APP_SUBTITLE)} · Select an internal demo workspace role below to explore automated
                    vendor verification, risk analytics, and self-service onboarding.
                </p>
                <div style="margin-top:0.85rem; display:inline-flex; align-items:center; gap:0.5rem;
                     background:#F8FAFC; border:1px solid #E2E8F0; border-radius:999px; padding:0.28rem 0.85rem;
                     font-size:0.76rem; color:#475569;">
                    <span>One-Click Demo Access · No Password Required</span>
                    <span class="vf-mono" style="color:#2563EB; font-weight:600;">v{html.escape(APP_VERSION)}</span>
                </div>
            </div>
            """
        )

        col_admin, col_rev = st.columns(2, gap="large")
        with col_admin:
            with st.container(border=True):
                st.html(
                    """
                    <div class="vf-role-card" style="padding:0.25rem 0.1rem 0.6rem 0.1rem;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.5rem;">
                            <span style="font-size:1.08rem; font-weight:700; color:#0F172A;">Admin Workspace</span>
                            <span style="background:#EFF6FF; color:#1D4ED8; border:1px solid #BFDBFE; border-radius:999px;
                                  padding:0.15rem 0.55rem; font-size:0.7rem; font-weight:600;">Full Access</span>
                        </div>
                        <p style="font-size:0.84rem; color:#475569; margin:0 0 0.75rem 0;">
                            Complete platform administration, external vendor invite management, and compliance configuration.
                        </p>
                        <ul style="margin:0 0 0.4rem 0; padding-left:1.15rem; font-size:0.81rem; color:#334155; line-height:1.65;">
                            <li>All 6 workspaces including <strong>Settings</strong></li>
                            <li>Generate <strong>Vendor Self-Service Invite Links</strong></li>
                            <li>Configure document rules, Live API &amp; AI keys</li>
                            <li>Approve, reject &amp; export ERP vendor records</li>
                        </ul>
                    </div>
                    """
                )
                st.button(
                    "Continue as Admin",
                    type="primary",
                    width="stretch",
                    key="login_admin_btn",
                    on_click=_login_as,
                    args=("Admin",),
                )

        with col_rev:
            with st.container(border=True):
                st.html(
                    """
                    <div class="vf-role-card" style="padding:0.25rem 0.1rem 0.6rem 0.1rem;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.5rem;">
                            <span style="font-size:1.08rem; font-weight:700; color:#0F172A;">Reviewer Workspace</span>
                            <span style="background:#F1F5F9; color:#334155; border:1px solid #CBD5E1; border-radius:999px;
                                  padding:0.15rem 0.55rem; font-size:0.7rem; font-weight:600;">Operations</span>
                        </div>
                        <p style="font-size:0.84rem; color:#475569; margin:0 0 0.75rem 0;">
                            Day-to-day procurement operations, automated verification runs, and exception review.
                        </p>
                        <ul style="margin:0 0 0.4rem 0; padding-left:1.15rem; font-size:0.81rem; color:#334155; line-height:1.65;">
                            <li>Dashboard, New Application &amp; Applications</li>
                            <li>Vendor Directory &amp; Analytics insights</li>
                            <li>Inspect evidence, risk meters &amp; audit timelines</li>
                            <li>Platform <strong>Settings</strong> restricted to Admins</li>
                        </ul>
                    </div>
                    """
                )
                st.button(
                    "Continue as Reviewer",
                    type="secondary",
                    width="stretch",
                    key="login_reviewer_btn",
                    on_click=_login_as,
                    args=("Reviewer",),
                )


# ---------------- ISOLATED VENDOR SELF-SERVICE PORTAL ----------------
if _is_vendor_portal:
    st.html("<style>section[data-testid='stSidebar'], [data-testid='collapsedControl'] {display:none !important;}</style>")
    from pages.vendor_portal import render_vendor_portal
    render_vendor_portal(_token)

# ---------------- DEMO RBAC LOGIN / WELCOME SCREEN ----------------
elif not _is_logged_in:
    _render_login_screen()

# ---------------- AUTHENTICATED INTERNAL WORKSPACE ----------------
else:
    if "current_page" not in st.session_state:
        st.session_state["current_page"] = "Dashboard"

    # Prevent Reviewers from staying on Settings if switched or deep-linked
    if _user_role != "Admin" and st.session_state.get("current_page") == "Settings":
        st.session_state["current_page"] = "Dashboard"

    # ---------------- LEFT SIDEBAR ----------------
    with st.sidebar:
        st.html(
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
            """
        )

        role_badge_html = _get_role_badge_html(str(_user_role))
        st.html(
            f"""
            <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:0.5rem;">
                <span style="font-size:0.72rem; font-weight:600; color:#64748B; text-transform:uppercase; letter-spacing:0.05em;">Signed In</span>
                {role_badge_html}
            </div>
            """
        )
        st.button(
            "Logout / Switch Role",
            type="secondary",
            width="stretch",
            key="logout_switch_role_btn",
            on_click=_logout,
        )

        for section_title, items in NAV_SECTIONS:
            st.html(f'<div class="vf-nav-section">{section_title}</div>')
            for key, label in items:
                if key == "Settings" and _user_role != "Admin":
                    st.button(
                        "🔒  Settings (Admin Only)",
                        type="secondary",
                        width="stretch",
                        key=f"nav_{key}",
                        disabled=True,
                    )
                    continue
                is_active = st.session_state["current_page"] == key
                st.button(
                    label,
                    type="primary" if is_active else "secondary",
                    width="stretch",
                    key=f"nav_{key}",
                    on_click=_set_page,
                    args=(key,),
                )

        st.html("<div style='height:1rem;'></div>")

        # Compact System Status Widget
        from database import is_postgres_enabled
        pg_active = is_postgres_enabled()
        db_label = "PostgreSQL" if pg_active else "SQLite DB"
        db_ok = True if pg_active else os.path.exists(DB_PATH)
        ai_ok = bool(get_groq_api_key() or get_gemini_api_key())
        db_pill = status_badge("Connected" if db_ok else "Missing")
        ai_pill = status_badge("Active" if ai_ok else "Rule Fallback")

        st.html(
            f"""
            <div class="vf-sys-widget">
                <div class="vf-sys-title">System Status</div>
                <div class="vf-sys-row">
                    <span>{db_label}</span>
                    {db_pill}
                </div>
                <div class="vf-sys-row">
                    <span>AI Engine</span>
                    {ai_pill}
                </div>
                <div style="font-size:0.7rem; color:#64748B; margin-top:0.45rem; border-top:1px solid #E2E8F0; padding-top:0.4rem;">
                    Role: {html.escape(str(_user_role))} · <span class="vf-mono">v{APP_VERSION}</span>
                </div>
            </div>
            """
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
