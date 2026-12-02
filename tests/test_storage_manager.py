"""
Tests for modules/storage_manager.py and database.py storage schema & migration helpers.
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from config import MAX_FILE_SIZE_BYTES
from database import (
    get_application_bundle,
    get_application_documents,
    init_db,
    migrate_existing_documents_to_storage,
    save_uploaded_documents,
    upsert_application,
)
from modules.storage_manager import (
    PROVIDER_LOCAL_PRIVATE,
    PROVIDER_POSTGRES_BLOB,
    PROVIDER_SUPABASE_PRIVATE,
    LocalPrivateStorage,
    StorageError,
    StorageManager,
    SupabasePrivateStorage,
    compute_sha256,
    sanitize_filename,
)


def test_sanitize_filename_and_validation(tmp_path):
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\test\\..\\my doc (1).pdf") == "my_doc__1_.pdf"
    assert sanitize_filename("...") == "document.bin"

    local = LocalPrivateStorage(base_dir=str(tmp_path))
    mgr = StorageManager(local_storage=local, provider_override=PROVIDER_LOCAL_PRIVATE)

    # Disallowed extension
    with pytest.raises(StorageError, match="Unsupported file format"):
        mgr.save_file("APP-1", "pan_document", "evil.exe", b"MZ123")

    # Empty bytes
    with pytest.raises(StorageError, match="empty"):
        mgr.save_file("APP-1", "pan_document", "empty.pdf", b"")

    # Oversized file
    with pytest.raises(StorageError, match="limit"):
        mgr.save_file("APP-1", "pan_document", "huge.pdf", b"a" * (MAX_FILE_SIZE_BYTES + 1))

    # Mismatched MIME type
    with pytest.raises(StorageError, match="MIME type"):
        mgr.save_file("APP-1", "pan_document", "doc.pdf", b"%PDF-1.4\nhello", mime_type="image/png")


def test_local_private_storage_lifecycle_and_traversal_guard(tmp_path):
    local = LocalPrivateStorage(base_dir=str(tmp_path))
    mgr = StorageManager(local_storage=local, provider_override=PROVIDER_LOCAL_PRIVATE)

    payload = b"%PDF-1.4\nConfidential GST Certificate"
    meta = mgr.save_file("APP-101", "gst_certificate", "../secret/gst_reg.pdf", payload, mime_type="application/pdf")

    assert meta["storage_provider"] == PROVIDER_LOCAL_PRIVATE
    assert meta["checksum_sha256"] == compute_sha256(payload)
    assert meta["file_size"] == len(payload)
    assert meta["mime_type"] == "application/pdf"
    # Never uses raw filename as path
    assert "gst_reg.pdf" not in meta["storage_key"]
    assert meta["storage_key"].startswith("APP-101/gst_certificate/")
    assert mgr.file_exists(meta["storage_key"], storage_provider=PROVIDER_LOCAL_PRIVATE) is True

    fetched = mgr.get_file(
        meta["storage_key"],
        storage_provider=PROVIDER_LOCAL_PRIVATE,
        expected_checksum=meta["checksum_sha256"],
    )
    assert fetched == payload

    # Checksum mismatch raises StorageError
    with pytest.raises(StorageError, match="Checksum verification failed"):
        mgr.get_file(
            meta["storage_key"],
            storage_provider=PROVIDER_LOCAL_PRIVATE,
            expected_checksum="0" * 64,
        )

    # Path traversal blocked on get/exists/delete/metadata
    assert mgr.get_file("../../etc/passwd", storage_provider=PROVIDER_LOCAL_PRIVATE) is None
    assert mgr.file_exists("../outside.pdf", storage_provider=PROVIDER_LOCAL_PRIVATE) is False
    assert mgr.delete_file("../outside.pdf", storage_provider=PROVIDER_LOCAL_PRIVATE) is False
    with pytest.raises(StorageError):
        mgr.get_file_metadata("../outside.pdf", storage_provider=PROVIDER_LOCAL_PRIVATE)

    info = mgr.get_file_metadata(meta["storage_key"], storage_provider=PROVIDER_LOCAL_PRIVATE)
    assert info["exists"] is True
    assert info["checksum_sha256"] == meta["checksum_sha256"]

    assert mgr.delete_file(meta["storage_key"], storage_provider=PROVIDER_LOCAL_PRIVATE) is True
    assert mgr.file_exists(meta["storage_key"], storage_provider=PROVIDER_LOCAL_PRIVATE) is False
    assert mgr.check_storage_health()["healthy"] is True


def test_supabase_private_storage_and_no_silent_fallback_in_prod(monkeypatch, tmp_path):
    monkeypatch.setenv("STREAMLIT_SHARING_MODE", "true")
    local = LocalPrivateStorage(base_dir=str(tmp_path))

    # Production without cloud config must refuse ephemeral local storage
    unconfigured_mgr = StorageManager(
        local_storage=local,
        supabase_storage=SupabasePrivateStorage(supabase_url="", service_role_key="", bucket=""),
    )
    assert unconfigured_mgr.check_storage_health()["healthy"] is False
    with pytest.raises(StorageError, match="(?i)ephemeral local storage is disabled"):
        unconfigured_mgr.save_file("APP-PROD-1", "pan_document", "pan.pdf", b"%PDF-1.4\nPAN")

    # Configure SupabasePrivateStorage with mocked requests
    store = {}

    def fake_post(url, headers=None, data=None, timeout=30):
        assert "/public/" not in url
        assert headers["Authorization"] == "Bearer srv-key"
        key = url.split("/object/private-docs/")[-1]
        store[key] = data
        return SimpleNamespace(status_code=200, text="ok", content=b"ok")

    def fake_get(url, headers=None, timeout=30):
        assert "/public/" not in url
        if "/storage/v1/bucket/" in url:
            return SimpleNamespace(
                status_code=200,
                content=b'{"id":"private-docs","public":false}',
                json=lambda: {"id": "private-docs", "public": False},
            )
        if "/storage/v1/object/info/" in url:
            key = url.split("/object/info/private-docs/")[-1]
            if key in store:
                return SimpleNamespace(
                    status_code=200,
                    content=b'{"size":10}',
                    json=lambda: {"metadata": {"size": len(store[key]), "mimetype": "application/pdf"}},
                )
            return SimpleNamespace(status_code=404, content=b"", text="not found")
        key = url.split("/object/private-docs/")[-1]
        if key in store:
            return SimpleNamespace(status_code=200, content=store[key], text="")
        return SimpleNamespace(status_code=404, content=b"", text="not found")

    def fake_delete(url, headers=None, json=None, timeout=30):
        for prefix in (json or {}).get("prefixes", []):
            store.pop(prefix, None)
        return SimpleNamespace(status_code=200, text="deleted")

    monkeypatch.setattr("modules.storage_manager.requests.post", fake_post)
    monkeypatch.setattr("modules.storage_manager.requests.get", fake_get)
    monkeypatch.setattr("modules.storage_manager.requests.delete", fake_delete)

    supa = SupabasePrivateStorage(
        supabase_url="https://example.supabase.co",
        service_role_key="srv-key",
        bucket="private-docs",
    )
    mgr = StorageManager(local_storage=local, supabase_storage=supa)
    assert mgr.active_provider == PROVIDER_SUPABASE_PRIVATE
    assert mgr.check_storage_health()["healthy"] is True

    payload = b"%PDF-1.4\nPrivate Supabase Doc"
    meta = mgr.save_file("APP-SUPA-1", "bank_proof", "cheque.pdf", payload, mime_type="application/pdf")
    assert meta["storage_provider"] == PROVIDER_SUPABASE_PRIVATE
    assert mgr.file_exists(meta["storage_key"], storage_provider=PROVIDER_SUPABASE_PRIVATE) is True
    assert mgr.get_file(meta["storage_key"], storage_provider=PROVIDER_SUPABASE_PRIVATE) == payload
    assert mgr.delete_file(meta["storage_key"], storage_provider=PROVIDER_SUPABASE_PRIVATE) is True
    assert mgr.file_exists(meta["storage_key"], storage_provider=PROVIDER_SUPABASE_PRIVATE) is False

    # Failure in Supabase upload must NOT silently fall back to local storage
    def failing_post(*args, **kwargs):
        return SimpleNamespace(status_code=500, text="Internal Server Error")

    monkeypatch.setattr("modules.storage_manager.requests.post", failing_post)
    with pytest.raises(StorageError, match="HTTP 500"):
        mgr.save_file("APP-SUPA-1", "bank_proof", "cheque.pdf", payload)
    assert list(tmp_path.rglob("*")) == []


def test_database_schema_migration_bundle_and_idempotent_storage_migration(tmp_path, monkeypatch):
    db_file = str(tmp_path / "legacy_vendorflow.db")

    # Create a legacy uploaded_documents table missing the new columns
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE vendor_applications (
            application_id TEXT PRIMARY KEY,
            submission_method TEXT DEFAULT 'Structured Form',
            legal_name TEXT DEFAULT '',
            trade_name TEXT DEFAULT '',
            business_type TEXT DEFAULT '',
            country TEXT DEFAULT 'India',
            address TEXT DEFAULT '',
            city TEXT DEFAULT '',
            state TEXT DEFAULT '',
            postal_code TEXT DEFAULT '',
            website TEXT DEFAULT '',
            contact_person TEXT DEFAULT '',
            contact_email TEXT DEFAULT '',
            contact_phone TEXT DEFAULT '',
            vendor_category TEXT DEFAULT '',
            description TEXT DEFAULT '',
            gstin TEXT DEFAULT '',
            pan TEXT DEFAULT '',
            tax_status TEXT DEFAULT '',
            tax_country TEXT DEFAULT 'India',
            account_holder_name TEXT DEFAULT '',
            bank_name TEXT DEFAULT '',
            account_number_masked TEXT DEFAULT '',
            ifsc_code TEXT DEFAULT '',
            account_type TEXT DEFAULT '',
            status TEXT DEFAULT 'DRAFT',
            processing_status TEXT DEFAULT 'Not Started',
            assigned_reviewer TEXT DEFAULT 'Procurement Queue',
            decision_reason TEXT DEFAULT '',
            human_review_required INTEGER DEFAULT 0,
            is_sample INTEGER DEFAULT 0,
            ai_extraction_json TEXT DEFAULT '{}',
            followup_subject TEXT DEFAULT '',
            followup_message TEXT DEFAULT '',
            followup_ready INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE uploaded_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id TEXT NOT NULL,
            slot_key TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_type TEXT NOT NULL,
            file_size_bytes INTEGER DEFAULT 0,
            storage_path TEXT DEFAULT '',
            upload_status TEXT DEFAULT 'Uploaded',
            classified_type TEXT DEFAULT 'Unrecognized Document',
            extraction_status TEXT DEFAULT 'Pending',
            review_status TEXT DEFAULT 'Pending Review',
            extracted_text TEXT DEFAULT '',
            is_readable INTEGER DEFAULT 1,
            uploaded_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()

    # init_db should safely ALTER TABLE and add all new columns
    init_db(db_file)
    conn = sqlite3.connect(db_file)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(uploaded_documents)").fetchall()}
    conn.close()
    for expected_col in (
        "file_blob",
        "document_id",
        "vendor_id",
        "document_type",
        "mime_type",
        "file_size",
        "storage_provider",
        "storage_key",
        "checksum_sha256",
        "upload_timestamp",
        "processing_status",
        "extraction_metadata_json",
    ):
        assert expected_col in cols

    app_id = upsert_application(
        {"application_id": "APP-MIG-1", "legal_name": "Migration Corp", "status": "PENDING"},
        db_path=db_file,
    )

    # Save 1 doc with disk file + 1 doc with blob only + 1 broken doc with no bytes
    disk_file = tmp_path / "legacy_gst.pdf"
    disk_bytes = b"%PDF-1.4\nLegacy Disk GST"
    disk_file.write_bytes(disk_bytes)
    blob_bytes = b"\x89PNG\r\n\x1a\nLegacyBlobPNG"

    saved = save_uploaded_documents(
        app_id,
        [
            {
                "slot_key": "gst_certificate",
                "file_name": "legacy_gst.pdf",
                "file_type": "PDF",
                "storage_path": str(disk_file),
                "extraction_metadata_json": {"source": "native"},
            },
            {
                "slot_key": "bank_proof",
                "file_name": "legacy_cheque.png",
                "file_type": "PNG",
                "file_bytes": blob_bytes,
                "vendor_id": "VND-99",
            },
            {
                "slot_key": "pan_document",
                "file_name": "missing.pdf",
                "file_type": "PDF",
                "storage_path": str(tmp_path / "does_not_exist.pdf"),
            },
        ],
        db_path=db_file,
    )
    assert len(saved) == 3
    assert saved[0]["document_id"].startswith("DOC-")
    assert saved[1]["vendor_id"] == "VND-99"
    assert json.loads(saved[0]["extraction_metadata_json"]) == {"source": "native"}

    bundle = get_application_bundle(app_id, db_path=db_file)
    assert bundle["application"]["application_id"] == app_id
    assert len(bundle["documents"]) == 3

    # Point UPLOAD_DIR for LocalPrivateStorage to isolated tmp_path/private_store
    private_store = tmp_path / "private_store"
    monkeypatch.setattr("modules.storage_manager.UPLOAD_DIR", str(private_store))
    # Also update default LocalPrivateStorage base_dir via monkeypatch on __init__ default or UPLOAD_DIR
    orig_init = LocalPrivateStorage.__init__
    monkeypatch.setattr(
        LocalPrivateStorage,
        "__init__",
        lambda self, base_dir=None: orig_init(self, base_dir or str(private_store)),
    )

    res1 = migrate_existing_documents_to_storage(target_provider=PROVIDER_LOCAL_PRIVATE, db_path=db_file)
    assert res1["total"] == 3
    assert res1["migrated"] == 2
    assert res1["failed"] == 1
    assert res1["skipped"] == 0

    # Originals preserved
    assert disk_file.exists()
    docs_after = get_application_documents(app_id, db_path=db_file)
    assert docs_after[0]["storage_provider"] == PROVIDER_LOCAL_PRIVATE
    assert docs_after[0]["checksum_sha256"] == compute_sha256(disk_bytes)
    assert docs_after[1]["storage_provider"] == PROVIDER_LOCAL_PRIVATE
    assert docs_after[1]["checksum_sha256"] == compute_sha256(blob_bytes)
    # Failed doc was NOT updated
    assert docs_after[2]["storage_provider"] == ""
    assert docs_after[2]["storage_key"] == ""

    # Second run is idempotent: already migrated docs are skipped, never duplicated
    res2 = migrate_existing_documents_to_storage(target_provider=PROVIDER_LOCAL_PRIVATE, db_path=db_file)
    assert res2["migrated"] == 0
    assert res2["skipped"] == 2
    assert res2["failed"] == 1


def test_postgres_blob_storage_and_public_bucket_rejection(tmp_path, monkeypatch):
    from modules.storage_manager import PostgresBlobStorage

    db_file = str(tmp_path / "pg_blob_sim.db")
    init_db(db_file)
    app_id = upsert_application(
        {"application_id": "APP-PGBLOB-1", "legal_name": "Blob Corp", "status": "PENDING"},
        db_path=db_file,
    )

    pg_blob = PostgresBlobStorage(db_path=db_file)
    mgr = StorageManager(postgres_storage=pg_blob, provider_override=PROVIDER_POSTGRES_BLOB)
    payload = b"%PDF-1.4\nPostgres Blob Doc"
    meta = mgr.save_file(app_id, "pan_document", "pan.pdf", payload, mime_type="application/pdf")
    assert meta["storage_provider"] == PROVIDER_POSTGRES_BLOB
    assert meta["file_blob"] == payload

    save_uploaded_documents(
        app_id,
        [
            {
                "slot_key": "pan_document",
                "file_name": "pan.pdf",
                "file_type": "PDF",
                "file_size": meta["file_size"],
                "storage_provider": PROVIDER_POSTGRES_BLOB,
                "storage_key": meta["storage_key"],
                "checksum_sha256": meta["checksum_sha256"],
                "file_bytes": payload,
            }
        ],
        db_path=db_file,
    )
    assert mgr.file_exists(meta["storage_key"], storage_provider=PROVIDER_POSTGRES_BLOB) is True
    assert mgr.get_file(meta["storage_key"], storage_provider=PROVIDER_POSTGRES_BLOB) == payload
    assert mgr.check_storage_health()["healthy"] is True
    assert mgr.delete_file(meta["storage_key"], storage_provider=PROVIDER_POSTGRES_BLOB) is True
    assert mgr.get_file(meta["storage_key"], storage_provider=PROVIDER_POSTGRES_BLOB) is None

    # Fallback retrieval via fallback_blob / fallback_path when primary storage key is absent
    assert mgr.get_file("", fallback_blob=payload, expected_checksum=meta["checksum_sha256"]) == payload
    fallback_file = tmp_path / "fallback.pdf"
    fallback_file.write_bytes(payload)
    assert mgr.get_file("", fallback_path=str(fallback_file)) == payload

    # Public Supabase bucket must be flagged unhealthy
    monkeypatch.setattr(
        "modules.storage_manager.requests.get",
        lambda url, headers=None, timeout=30: SimpleNamespace(
            status_code=200,
            content=b'{"id":"public-docs","public":true}',
            json=lambda: {"id": "public-docs", "public": True},
        ),
    )
    supa_pub = SupabasePrivateStorage(
        supabase_url="https://example.supabase.co",
        service_role_key="srv-key",
        bucket="public-docs",
    )
    health = supa_pub.check_health()
    assert health["healthy"] is False
    assert "public" in health["message"].lower()
