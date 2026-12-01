"""
In-memory Streamlit cache layer keyed by DB_REVISION so page transitions
(Dashboard <-> Analytics <-> Applications <-> Vendor Directory) execute with
zero redundant SQLite disk reads while invalidating immediately on any write.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import streamlit as st

from database import (
    get_all_processing_logs,
    get_all_validation_results,
    get_application,
    get_application_documents,
    get_db_revision,
    get_decision_history,
    get_processing_logs,
    get_validation_results,
    list_applications,
    list_vendors,
)


@st.cache_data(show_spinner=False)
def _cached_apps(rev: int) -> List[Dict[str, Any]]:
    return list_applications(include_samples=True)


@st.cache_data(show_spinner=False)
def _cached_vendors(rev: int) -> List[Dict[str, Any]]:
    return list_vendors()


@st.cache_data(show_spinner=False)
def _cached_validations(rev: int) -> List[Dict[str, Any]]:
    return get_all_validation_results()


@st.cache_data(show_spinner=False)
def _cached_logs(rev: int) -> List[Dict[str, Any]]:
    return get_all_processing_logs()


@st.cache_data(show_spinner=False)
def _cached_app_bundle(
    rev: int, application_id: str
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    return (
        get_application(application_id),
        get_application_documents(application_id),
        get_validation_results(application_id),
        get_processing_logs(application_id),
        get_decision_history(application_id),
    )


def get_apps_cached() -> List[Dict[str, Any]]:
    return _cached_apps(get_db_revision())


def get_vendors_cached() -> List[Dict[str, Any]]:
    return _cached_vendors(get_db_revision())


def get_all_validations_cached() -> List[Dict[str, Any]]:
    return _cached_validations(get_db_revision())


def get_all_logs_cached() -> List[Dict[str, Any]]:
    return _cached_logs(get_db_revision())


def get_application_bundle_cached(
    application_id: str,
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    return _cached_app_bundle(get_db_revision(), application_id)
