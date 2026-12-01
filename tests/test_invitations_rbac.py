"""
Tests for UTC timestamp normalization, single-use vendor invitation lifecycle,
and non-SQLite API key resolution in config.py.
"""

from __future__ import annotations

from datetime import datetime, timezone
import sys
import types

import config
from database import (
    _split_sql_statements,
    _translate_qmarks,
    create_vendor_invitation,
    deactivate_vendor_invitation,
    delete_vendor_invitation,
    get_application_documents,
    get_database_url,
    get_db_revision,
    get_vendor_invitation,
    init_db,
    is_postgres_enabled,
    list_vendor_invitations,
    mark_invitation_used,
    replace_application_documents,
    save_setting,
    upsert_application,
    utc_now_str,
)


def test_utc_now_str_matches_utc_clock():
    before = datetime.now(timezone.utc).replace(microsecond=0)
    ts = utc_now_str()
    after = datetime.now(timezone.utc).replace(microsecond=0)

    parsed = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    assert before <= parsed <= after


def test_vendor_invitation_lifecycle(tmp_path):
    db_file = str(tmp_path / "invitations.db")
    init_db(db_file)

    rev0 = get_db_revision()
    inv1 = create_vendor_invitation(
        vendor_name="Acme Logistics Pvt Ltd",
        vendor_email="ops@acmelogistics.in",
        created_by="Admin",
        db_path=db_file,
    )
    rev1 = get_db_revision()
    assert rev1 == rev0 + 1

    assert inv1["token"].startswith("INV-")
    assert len(inv1["token"]) == 14
    assert inv1["vendor_name"] == "Acme Logistics Pvt Ltd"
    assert inv1["vendor_email"] == "ops@acmelogistics.in"
    assert inv1["status"] == "ACTIVE"
    assert inv1["application_id"] == ""
    assert inv1["created_by"] == "Admin"
    assert inv1["created_at"]
    assert inv1["used_at"] == ""

    fetched = get_vendor_invitation(inv1["token"], db_path=db_file)
    assert fetched is not None
    assert fetched["token"] == inv1["token"]
    assert fetched["status"] == "ACTIVE"

    assert get_vendor_invitation("INV-NONEXISTENT", db_path=db_file) is None
    assert get_vendor_invitation("", db_path=db_file) is None

    inv2 = create_vendor_invitation(
        vendor_name="Zenith Supplies",
        vendor_email="finance@zenith.io",
        created_by="Procurement Lead",
        db_path=db_file,
    )

    all_invs = list_vendor_invitations(db_path=db_file)
    assert len(all_invs) == 2
    assert all_invs[0]["token"] == inv2["token"]
    assert all_invs[1]["token"] == inv1["token"]

    rev_before_use = get_db_revision()
    mark_invitation_used(inv1["token"], "APP-2026-0001", db_path=db_file)
    assert get_db_revision() == rev_before_use + 1

    used = get_vendor_invitation(inv1["token"], db_path=db_file)
    assert used is not None
    assert used["status"] == "USED"
    assert used["application_id"] == "APP-2026-0001"
    assert used["used_at"] != ""

    rev_before_del = get_db_revision()
    assert delete_vendor_invitation(inv2["token"], db_path=db_file) is True
    assert get_db_revision() == rev_before_del + 1
    assert get_vendor_invitation(inv2["token"], db_path=db_file) is None
    remaining = list_vendor_invitations(db_path=db_file)
    assert [r["token"] for r in remaining] == [inv1["token"]]
    assert delete_vendor_invitation(inv2["token"], db_path=db_file) is False
    assert delete_vendor_invitation("INV-NONEXISTENT", db_path=db_file) is False

    # Deactivate ACTIVE link -> REVOKED; USED / already REVOKED links return False
    inv3 = create_vendor_invitation(
        vendor_name="Delta Freight",
        vendor_email="admin@deltafreight.in",
        created_by="Admin",
        db_path=db_file,
    )
    rev_before_deact = get_db_revision()
    assert deactivate_vendor_invitation(inv3["token"], db_path=db_file) is True
    assert get_db_revision() == rev_before_deact + 1
    revoked = get_vendor_invitation(inv3["token"], db_path=db_file)
    assert revoked is not None
    assert revoked["status"] == "REVOKED"
    # Already REVOKED or USED cannot be deactivated again
    assert deactivate_vendor_invitation(inv3["token"], db_path=db_file) is False
    assert deactivate_vendor_invitation(inv1["token"], db_path=db_file) is False
    assert deactivate_vendor_invitation("INV-NONEXISTENT", db_path=db_file) is False


def test_api_keys_ignore_sqlite_app_settings(tmp_path, monkeypatch):
    db_file = str(tmp_path / "keys.db")
    init_db(db_file)
    save_setting("gemini_api_key", "AIzaSy-sqlite-plaintext-secret", db_path=db_file)
    save_setting("groq_api_key", "gsk_sqlite_plaintext_secret", db_path=db_file)

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    # Ensure even if database.get_setting is pointed at the test DB, config never reads it
    monkeypatch.setattr(
        "database.get_setting",
        lambda key, default=None: {
            "gemini_api_key": "AIzaSy-sqlite-plaintext-secret",
            "groq_api_key": "gsk_sqlite_plaintext_secret",
        }.get(key, default),
    )

    fake_st = types.SimpleNamespace(secrets={}, session_state={})
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)

    assert config.get_gemini_api_key() == ""
    assert config.get_groq_api_key() == ""

    # Verify session_state and env vars still work as expected
    fake_st.session_state["runtime_gemini_api_key"] = "AIzaSy-runtime-key"
    fake_st.session_state["runtime_groq_api_key"] = "gsk_runtime_key"
    assert config.get_gemini_api_key() == "AIzaSy-runtime-key"
    assert config.get_groq_api_key() == "gsk_runtime_key"

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSy-env-key")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_env_key")
    assert config.get_gemini_api_key() == "AIzaSy-env-key"
    assert config.get_groq_api_key() == "gsk_env_key"


def test_revoked_invitation_blocks_vendor_portal(tmp_path, monkeypatch):
    import pages.vendor_portal as vendor_portal

    db_file = str(tmp_path / "revoked_portal.db")
    init_db(db_file)
    inv = create_vendor_invitation(vendor_name="Revoked Co", db_path=db_file)
    assert deactivate_vendor_invitation(inv["token"], db_path=db_file) is True

    monkeypatch.setattr(
        vendor_portal.database,
        "get_vendor_invitation",
        lambda tok: get_vendor_invitation(tok, db_path=db_file),
    )

    rendered_html = []
    form_called = []
    monkeypatch.setattr(vendor_portal.st, "html", lambda body, **kw: rendered_html.append(body))
    monkeypatch.setattr(vendor_portal.st, "columns", lambda *a, **kw: form_called.append(True))

    vendor_portal.render_vendor_portal(inv["token"])

    combined = "\n".join(rendered_html)
    assert "This invitation link has been deactivated by the administrator and can no longer be used." in combined
    assert form_called == []


def test_file_blob_persistence_and_disk_fallback(tmp_path):
    db_file = str(tmp_path / "blobs.db")
    init_db(db_file)
    app_id = upsert_application(
        {"application_id": "APP-BLOB-001", "legal_name": "Blob Corp", "status": "PENDING"},
        db_path=db_file,
    )

    disk_file = tmp_path / "sample_pan.pdf"
    disk_bytes = b"%PDF-1.4\nSample PAN Document"
    disk_file.write_bytes(disk_bytes)
    direct_bytes = b"\x89PNG\r\n\x1a\nFakeImageBytes"

    replace_application_documents(
        app_id,
        [
            {
                "slot_key": "pan_document",
                "file_name": "sample_pan.pdf",
                "file_type": "PDF",
                "file_size_bytes": len(disk_bytes),
                "storage_path": str(disk_file),
            },
            {
                "slot_key": "bank_proof",
                "file_name": "cheque.png",
                "file_type": "PNG",
                "file_size_bytes": len(direct_bytes),
                "storage_path": "",
                "file_bytes": direct_bytes,
            },
        ],
        db_path=db_file,
    )

    # Simulate ephemeral filesystem wipe (e.g., Render container sleep/restart)
    disk_file.unlink()
    assert not disk_file.exists()

    docs = get_application_documents(app_id, db_path=db_file)
    assert len(docs) == 2
    assert isinstance(docs[0]["file_blob"], bytes)
    assert docs[0]["file_blob"] == disk_bytes
    assert isinstance(docs[1]["file_blob"], bytes)
    assert docs[1]["file_blob"] == direct_bytes


def test_database_url_detection_and_sql_translation(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert get_database_url() == ""
    assert is_postgres_enabled() is False
    assert is_postgres_enabled(str(tmp_path / "local.db")) is False

    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@host:5432/vendorflow")
    assert get_database_url() == "postgresql://user:pass@host:5432/vendorflow"
    assert is_postgres_enabled() is True
    # Custom tmp_path DBs must always use SQLite so tests stay isolated
    assert is_postgres_enabled(str(tmp_path / "isolated_test.db")) is False

    translated = _translate_qmarks(
        "SELECT * FROM t WHERE a = ? AND note = 'is it ok?' AND b = ?"
    )
    assert translated == "SELECT * FROM t WHERE a = %s AND note = 'is it ok?' AND b = %s"

    stmts = _split_sql_statements("DELETE FROM a; INSERT INTO b VALUES ('x;y');")
    assert stmts == ["DELETE FROM a", "INSERT INTO b VALUES ('x;y')"]
