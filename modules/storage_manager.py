"""
Secure, provider-agnostic private document storage layer for VendorFlow AI.

Supports:
  - LocalPrivateStorage: Local filesystem storage under UPLOAD_DIR with
    path-traversal protection and UUID/hash-based keys (dev/tests).
  - SupabasePrivateStorage: Server-side private bucket storage via Supabase
    Storage REST API (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_STORAGE_BUCKET).
  - PostgresBlobStorage: PostgreSQL BYTEA storage in uploaded_documents when
    DATABASE_URL is configured without Supabase Storage.

Production safety:
  When running in production (STREAMLIT_SHARING_MODE, RENDER, or DATABASE_URL set),
  failures in configured cloud storage NEVER silently fall back to ephemeral local
  storage; an explicit StorageError is raised instead.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import requests

from config import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_BYTES, UPLOAD_DIR

PROVIDER_LOCAL_PRIVATE = "local_private"
PROVIDER_SUPABASE_PRIVATE = "supabase_private"
PROVIDER_POSTGRES_BLOB = "postgres_blob"

ALLOWED_MIME_TYPES: Dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "png": {"image/png"},
    "jpg": {"image/jpeg", "image/jpg"},
    "jpeg": {"image/jpeg", "image/jpg"},
}

DEFAULT_MIME_FOR_EXT: Dict[str, str] = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
}


class StorageError(RuntimeError):
    """Explicit error raised when storage validation, upload, or retrieval fails."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _get_config_value(name: str, default: str = "") -> str:
    """Reads a setting from environment variables first, then Streamlit secrets."""
    val = os.getenv(name, "").strip()
    if val:
        return val
    try:
        import streamlit as st

        if name in st.secrets:
            sec_val = str(st.secrets[name]).strip()
            if sec_val:
                return sec_val
    except Exception:
        pass
    return default


def is_production_environment() -> bool:
    """Returns True when running in a cloud/production environment with ephemeral disk."""
    for env_var in ("STREAMLIT_SHARING_MODE", "RENDER", "DATABASE_URL"):
        val = _get_config_value(env_var, "")
        if val and val.lower() not in {"0", "false", "no"}:
            return True
    return False


def sanitize_filename(filename: str) -> str:
    """
    Sanitizes a user-supplied filename by stripping directory components,
    null bytes, and unsafe characters while preserving a safe extension.
    """
    raw = str(filename or "").replace("\x00", "").strip()
    # Handle both POSIX and Windows separators regardless of host OS
    base = raw.replace("\\", "/").split("/")[-1]
    base = base.lstrip(".")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    cleaned = re.sub(r"\.{2,}", ".", cleaned).strip("._")
    if not cleaned:
        return "document.bin"
    if len(cleaned) > 120:
        stem, ext = os.path.splitext(cleaned)
        cleaned = f"{stem[:100]}{ext[:20]}"
    return cleaned


def compute_sha256(file_bytes: bytes) -> str:
    """Returns lowercase hex SHA-256 digest of file_bytes."""
    return hashlib.sha256(file_bytes).hexdigest()


def verify_checksum(file_bytes: bytes, expected_sha256: str) -> bool:
    """Verifies that file_bytes matches expected_sha256."""
    if not expected_sha256 or file_bytes is None:
        return False
    return compute_sha256(file_bytes).lower() == str(expected_sha256).strip().lower()


def validate_file_input(
    filename: str,
    file_bytes: bytes,
    mime_type: str = "",
) -> Tuple[str, str, str]:
    """
    Validates filename extension, MIME type, non-empty content, and size limit.
    Returns (sanitized_filename, normalized_ext, resolved_mime_type).
    Raises StorageError on any validation failure.
    """
    if not filename or not str(filename).strip():
        raise StorageError("Missing filename.")

    safe_name = sanitize_filename(filename)
    ext = os.path.splitext(safe_name)[1].lower().lstrip(".")
    if ext not in ALLOWED_EXTENSIONS:
        allowed_str = ", ".join(sorted(e.upper() for e in ALLOWED_EXTENSIONS))
        raise StorageError(f"Unsupported file format '.{ext}'. Allowed formats: {allowed_str}.")

    if not isinstance(file_bytes, (bytes, bytearray, memoryview)) or len(file_bytes) == 0:
        raise StorageError("Uploaded file is empty (0 bytes).")

    raw_bytes = bytes(file_bytes)
    if len(raw_bytes) > MAX_FILE_SIZE_BYTES:
        mb = round(len(raw_bytes) / (1024 * 1024), 2)
        max_mb = round(MAX_FILE_SIZE_BYTES / (1024 * 1024), 2)
        raise StorageError(f"File size ({mb} MB) exceeds the {max_mb} MB limit.")

    clean_mime = str(mime_type or "").split(";")[0].strip().lower()
    if clean_mime and clean_mime != "application/octet-stream":
        allowed_mimes = ALLOWED_MIME_TYPES.get(ext, set())
        if clean_mime not in allowed_mimes:
            raise StorageError(
                f"MIME type '{clean_mime}' does not match allowed types for '.{ext}'."
            )
    else:
        guessed, _ = mimetypes.guess_type(safe_name)
        clean_mime = guessed or DEFAULT_MIME_FOR_EXT.get(ext, "application/octet-stream")

    return safe_name, ext, clean_mime


def _generate_storage_key(application_id: str, slot_key: str, ext: str, checksum: str) -> str:
    safe_app = re.sub(r"[^A-Za-z0-9_-]", "", str(application_id or "")) or "APP_UNKNOWN"
    safe_slot = re.sub(r"[^A-Za-z0-9_-]", "", str(slot_key or "")) or "other_compliance"
    unique_id = uuid.uuid4().hex[:16]
    short_hash = checksum[:12]
    return f"{safe_app}/{safe_slot}/{unique_id}_{short_hash}.{ext}"


def _assert_safe_relative_key(storage_key: str) -> str:
    """Guards against path traversal, absolute paths, and null bytes in storage keys."""
    if not storage_key or not isinstance(storage_key, str):
        raise StorageError("Invalid empty storage key.")
    if "\x00" in storage_key:
        raise StorageError("Invalid storage key containing null byte.")
    normalized = storage_key.replace("\\", "/").strip()
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise StorageError("Absolute paths are not permitted in storage keys.")
    parts = [p for p in normalized.split("/") if p]
    if not parts or any(p in {".", ".."} for p in parts):
        raise StorageError("Path traversal detected in storage key.")
    return "/".join(parts)


class LocalPrivateStorage:
    """Private local filesystem storage under UPLOAD_DIR with path-traversal protection."""

    provider_name = PROVIDER_LOCAL_PRIVATE

    def __init__(self, base_dir: str = UPLOAD_DIR):
        self.base_dir = os.path.abspath(base_dir)

    def _resolve_safe_path(self, storage_key: str) -> str:
        safe_key = _assert_safe_relative_key(storage_key)
        target = os.path.abspath(os.path.join(self.base_dir, *safe_key.split("/")))
        base_real = os.path.realpath(self.base_dir)
        target_real = os.path.realpath(target)
        if os.path.commonpath([base_real, target_real]) != base_real:
            raise StorageError("Path traversal attempt blocked.")
        if target_real == base_real:
            raise StorageError("Storage key cannot point to base directory.")
        return target_real

    def save_file(
        self,
        application_id: str,
        slot_key: str,
        filename: str,
        file_bytes: bytes,
        mime_type: str = "",
    ) -> Dict[str, Any]:
        safe_name, ext, resolved_mime = validate_file_input(filename, file_bytes, mime_type)
        raw_bytes = bytes(file_bytes)
        checksum = compute_sha256(raw_bytes)
        storage_key = _generate_storage_key(application_id, slot_key, ext, checksum)
        target_path = self._resolve_safe_path(storage_key)

        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        with open(target_path, "wb") as f:
            f.write(raw_bytes)

        meta = {
            "storage_provider": self.provider_name,
            "storage_key": storage_key,
            "storage_path": target_path,
            "original_filename": safe_name,
            "mime_type": resolved_mime,
            "file_size": len(raw_bytes),
            "checksum_sha256": checksum,
            "upload_timestamp": _utc_now_iso(),
        }
        meta_path = f"{target_path}.meta.json"
        try:
            with open(meta_path, "w", encoding="utf-8") as mf:
                json.dump(meta, mf)
        except OSError:
            pass
        return meta

    def get_file(self, storage_key: str) -> Optional[bytes]:
        try:
            target_path = self._resolve_safe_path(storage_key)
        except StorageError:
            return None
        if not os.path.isfile(target_path):
            return None
        try:
            with open(target_path, "rb") as f:
                return f.read()
        except OSError:
            return None

    def delete_file(self, storage_key: str) -> bool:
        try:
            target_path = self._resolve_safe_path(storage_key)
        except StorageError:
            return False
        deleted = False
        if os.path.isfile(target_path):
            os.remove(target_path)
            deleted = True
        meta_path = f"{target_path}.meta.json"
        if os.path.isfile(meta_path):
            try:
                os.remove(meta_path)
            except OSError:
                pass
        return deleted

    def file_exists(self, storage_key: str) -> bool:
        try:
            target_path = self._resolve_safe_path(storage_key)
            return os.path.isfile(target_path)
        except StorageError:
            return False

    def get_file_metadata(self, storage_key: str) -> Dict[str, Any]:
        target_path = self._resolve_safe_path(storage_key)
        if not os.path.isfile(target_path):
            return {"exists": False, "storage_provider": self.provider_name, "storage_key": storage_key}

        meta_path = f"{target_path}.meta.json"
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    meta = json.load(mf)
                meta["exists"] = True
                return meta
            except Exception:
                pass

        with open(target_path, "rb") as f:
            data = f.read()
        return {
            "exists": True,
            "storage_provider": self.provider_name,
            "storage_key": storage_key,
            "storage_path": target_path,
            "file_size": len(data),
            "checksum_sha256": compute_sha256(data),
        }

    def check_health(self) -> Dict[str, Any]:
        try:
            os.makedirs(self.base_dir, exist_ok=True)
            writable = os.access(self.base_dir, os.W_OK)
            return {
                "healthy": writable,
                "provider": self.provider_name,
                "base_dir": self.base_dir,
                "ephemeral": is_production_environment(),
                "message": "Local private storage is writable." if writable else "Local storage directory is not writable.",
            }
        except Exception as exc:
            return {
                "healthy": False,
                "provider": self.provider_name,
                "base_dir": self.base_dir,
                "ephemeral": is_production_environment(),
                "message": f"Local storage health check failed: {exc}",
            }


class SupabasePrivateStorage:
    """
    Server-side private bucket storage using Supabase Storage REST API.
    Requires SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, and SUPABASE_STORAGE_BUCKET.
    Never uses or exposes public bucket URLs.
    """

    provider_name = PROVIDER_SUPABASE_PRIVATE

    def __init__(
        self,
        supabase_url: Optional[str] = None,
        service_role_key: Optional[str] = None,
        bucket: Optional[str] = None,
        timeout: int = 30,
    ):
        self.supabase_url = (supabase_url or _get_config_value("SUPABASE_URL")).rstrip("/")
        self.service_role_key = service_role_key or _get_config_value("SUPABASE_SERVICE_ROLE_KEY")
        self.bucket = bucket or _get_config_value("SUPABASE_STORAGE_BUCKET")
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.supabase_url and self.service_role_key and self.bucket)

    def _headers(self, content_type: Optional[str] = None) -> Dict[str, str]:
        if not self.is_configured():
            raise StorageError(
                "SupabasePrivateStorage is not configured (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_STORAGE_BUCKET required)."
            )
        headers = {
            "Authorization": f"Bearer {self.service_role_key}",
            "apikey": self.service_role_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _object_url(self, storage_key: str) -> str:
        safe_key = _assert_safe_relative_key(storage_key)
        encoded_bucket = quote(self.bucket, safe="")
        encoded_key = quote(safe_key, safe="/")
        return f"{self.supabase_url}/storage/v1/object/{encoded_bucket}/{encoded_key}"

    def save_file(
        self,
        application_id: str,
        slot_key: str,
        filename: str,
        file_bytes: bytes,
        mime_type: str = "",
    ) -> Dict[str, Any]:
        safe_name, ext, resolved_mime = validate_file_input(filename, file_bytes, mime_type)
        raw_bytes = bytes(file_bytes)
        checksum = compute_sha256(raw_bytes)
        storage_key = _generate_storage_key(application_id, slot_key, ext, checksum)

        headers = self._headers(content_type=resolved_mime)
        headers["x-upsert"] = "false"
        url = self._object_url(storage_key)
        try:
            resp = requests.post(url, headers=headers, data=raw_bytes, timeout=self.timeout)
        except requests.RequestException as exc:
            raise StorageError(f"Supabase Storage upload failed: {exc}") from exc

        if resp.status_code not in (200, 201):
            raise StorageError(
                f"Supabase Storage upload failed with HTTP {resp.status_code}: {resp.text[:300]}"
            )

        return {
            "storage_provider": self.provider_name,
            "storage_key": storage_key,
            "storage_path": "",
            "original_filename": safe_name,
            "mime_type": resolved_mime,
            "file_size": len(raw_bytes),
            "checksum_sha256": checksum,
            "upload_timestamp": _utc_now_iso(),
        }

    def get_file(self, storage_key: str) -> Optional[bytes]:
        if not self.is_configured():
            raise StorageError("SupabasePrivateStorage is not configured.")
        url = self._object_url(storage_key)
        try:
            resp = requests.get(url, headers=self._headers(), timeout=self.timeout)
        except requests.RequestException as exc:
            raise StorageError(f"Supabase Storage download failed: {exc}") from exc

        if resp.status_code == 404:
            return None
        if resp.status_code == 400 and "not_found" in resp.text.lower():
            return None
        if resp.status_code != 200:
            raise StorageError(
                f"Supabase Storage download failed with HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return resp.content

    def delete_file(self, storage_key: str) -> bool:
        if not self.is_configured():
            raise StorageError("SupabasePrivateStorage is not configured.")
        safe_key = _assert_safe_relative_key(storage_key)
        encoded_bucket = quote(self.bucket, safe="")
        url = f"{self.supabase_url}/storage/v1/object/{encoded_bucket}"
        try:
            resp = requests.delete(
                url,
                headers=self._headers(content_type="application/json"),
                json={"prefixes": [safe_key]},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise StorageError(f"Supabase Storage delete failed: {exc}") from exc

        if resp.status_code == 404:
            return False
        if resp.status_code not in (200, 204):
            raise StorageError(
                f"Supabase Storage delete failed with HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return True

    def file_exists(self, storage_key: str) -> bool:
        meta = self.get_file_metadata(storage_key)
        return bool(meta.get("exists"))

    def get_file_metadata(self, storage_key: str) -> Dict[str, Any]:
        if not self.is_configured():
            raise StorageError("SupabasePrivateStorage is not configured.")
        safe_key = _assert_safe_relative_key(storage_key)
        encoded_bucket = quote(self.bucket, safe="")
        encoded_key = quote(safe_key, safe="/")
        info_url = f"{self.supabase_url}/storage/v1/object/info/{encoded_bucket}/{encoded_key}"
        try:
            resp = requests.get(info_url, headers=self._headers(), timeout=self.timeout)
        except requests.RequestException as exc:
            raise StorageError(f"Supabase Storage metadata lookup failed: {exc}") from exc

        if resp.status_code in (400, 404):
            return {"exists": False, "storage_provider": self.provider_name, "storage_key": safe_key}
        if resp.status_code != 200:
            raise StorageError(
                f"Supabase Storage metadata lookup failed with HTTP {resp.status_code}: {resp.text[:300]}"
            )
        data = resp.json() if resp.content else {}
        metadata = data.get("metadata") or {}
        return {
            "exists": True,
            "storage_provider": self.provider_name,
            "storage_key": safe_key,
            "file_size": metadata.get("size") or data.get("size", 0),
            "mime_type": metadata.get("mimetype") or data.get("content_type", ""),
            "etag": metadata.get("eTag") or data.get("etag", ""),
            "updated_at": data.get("updated_at", ""),
        }

    def check_health(self) -> Dict[str, Any]:
        if not self.is_configured():
            return {
                "healthy": False,
                "provider": self.provider_name,
                "message": "Supabase Storage credentials are not configured.",
            }
        encoded_bucket = quote(self.bucket, safe="")
        url = f"{self.supabase_url}/storage/v1/bucket/{encoded_bucket}"
        try:
            resp = requests.get(url, headers=self._headers(), timeout=self.timeout)
            if resp.status_code != 200:
                return {
                    "healthy": False,
                    "provider": self.provider_name,
                    "bucket": self.bucket,
                    "message": f"Bucket check failed with HTTP {resp.status_code}: {resp.text[:200]}",
                }
            bucket_info = resp.json() if resp.content else {}
            is_public = bool(bucket_info.get("public", False))
            if is_public:
                return {
                    "healthy": False,
                    "provider": self.provider_name,
                    "bucket": self.bucket,
                    "public": True,
                    "message": f"Bucket '{self.bucket}' is marked public; private bucket required.",
                }
            return {
                "healthy": True,
                "provider": self.provider_name,
                "bucket": self.bucket,
                "public": False,
                "message": f"Supabase private bucket '{self.bucket}' is reachable and private.",
            }
        except requests.RequestException as exc:
            return {
                "healthy": False,
                "provider": self.provider_name,
                "bucket": self.bucket,
                "message": f"Supabase Storage health check error: {exc}",
            }


class PostgresBlobStorage:
    """
    PostgreSQL BYTEA storage backend using uploaded_documents.file_blob
    when DATABASE_URL is configured without Supabase Storage.
    """

    provider_name = PROVIDER_POSTGRES_BLOB

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path

    def _get_conn_ctx(self):
        from config import DB_PATH
        from database import get_connection, init_db

        target_db = self.db_path or DB_PATH
        init_db(target_db)
        return get_connection(target_db)

    def save_file(
        self,
        application_id: str,
        slot_key: str,
        filename: str,
        file_bytes: bytes,
        mime_type: str = "",
    ) -> Dict[str, Any]:
        safe_name, ext, resolved_mime = validate_file_input(filename, file_bytes, mime_type)
        raw_bytes = bytes(file_bytes)
        checksum = compute_sha256(raw_bytes)
        storage_key = _generate_storage_key(application_id, slot_key, ext, checksum)

        # Verify database connectivity immediately so failures are never silent
        try:
            with self._get_conn_ctx() as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception as exc:
            raise StorageError(f"PostgreSQL blob storage unavailable: {exc}") from exc

        return {
            "storage_provider": self.provider_name,
            "storage_key": storage_key,
            "storage_path": "",
            "original_filename": safe_name,
            "mime_type": resolved_mime,
            "file_size": len(raw_bytes),
            "checksum_sha256": checksum,
            "upload_timestamp": _utc_now_iso(),
            "file_blob": raw_bytes,
        }

    def get_file(self, storage_key: str) -> Optional[bytes]:
        safe_key = _assert_safe_relative_key(storage_key)
        try:
            with self._get_conn_ctx() as conn:
                row = conn.execute(
                    "SELECT file_blob FROM uploaded_documents WHERE storage_key = ? ORDER BY id DESC LIMIT 1",
                    (safe_key,),
                ).fetchone()
        except Exception as exc:
            raise StorageError(f"PostgreSQL blob retrieval failed: {exc}") from exc
        if not row:
            return None
        blob = row["file_blob"]
        if blob is None:
            return None
        return bytes(blob) if isinstance(blob, (memoryview, bytearray)) else bytes(blob)

    def delete_file(self, storage_key: str) -> bool:
        safe_key = _assert_safe_relative_key(storage_key)
        try:
            with self._get_conn_ctx() as conn:
                cur = conn.execute(
                    "UPDATE uploaded_documents SET file_blob = NULL WHERE storage_key = ?",
                    (safe_key,),
                )
                return cur.rowcount > 0
        except Exception as exc:
            raise StorageError(f"PostgreSQL blob delete failed: {exc}") from exc

    def file_exists(self, storage_key: str) -> bool:
        try:
            safe_key = _assert_safe_relative_key(storage_key)
            with self._get_conn_ctx() as conn:
                row = conn.execute(
                    "SELECT 1 FROM uploaded_documents WHERE storage_key = ? AND file_blob IS NOT NULL LIMIT 1",
                    (safe_key,),
                ).fetchone()
            return row is not None
        except Exception:
            return False

    def get_file_metadata(self, storage_key: str) -> Dict[str, Any]:
        safe_key = _assert_safe_relative_key(storage_key)
        with self._get_conn_ctx() as conn:
            row = conn.execute(
                """
                SELECT storage_provider, storage_key, file_name, mime_type, file_size,
                       checksum_sha256, upload_timestamp, file_blob
                FROM uploaded_documents
                WHERE storage_key = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (safe_key,),
            ).fetchone()
        if not row:
            return {"exists": False, "storage_provider": self.provider_name, "storage_key": safe_key}
        return {
            "exists": row["file_blob"] is not None,
            "storage_provider": row["storage_provider"] or self.provider_name,
            "storage_key": row["storage_key"],
            "original_filename": row["file_name"],
            "mime_type": row["mime_type"],
            "file_size": row["file_size"],
            "checksum_sha256": row["checksum_sha256"],
            "upload_timestamp": row["upload_timestamp"],
        }

    def check_health(self) -> Dict[str, Any]:
        try:
            with self._get_conn_ctx() as conn:
                conn.execute("SELECT 1").fetchone()
            return {
                "healthy": True,
                "provider": self.provider_name,
                "message": "PostgreSQL blob storage is reachable.",
            }
        except Exception as exc:
            return {
                "healthy": False,
                "provider": self.provider_name,
                "message": f"PostgreSQL blob storage health check failed: {exc}",
            }


def resolve_active_provider() -> str:
    """Determines the active storage provider from environment/secrets configuration."""
    supa = SupabasePrivateStorage()
    if supa.is_configured():
        return PROVIDER_SUPABASE_PRIVATE
    if _get_config_value("DATABASE_URL", ""):
        return PROVIDER_POSTGRES_BLOB
    return PROVIDER_LOCAL_PRIVATE


class StorageManager:
    """Unified storage facade routing operations to the configured private backend."""

    def __init__(
        self,
        local_storage: Optional[LocalPrivateStorage] = None,
        supabase_storage: Optional[SupabasePrivateStorage] = None,
        postgres_storage: Optional[PostgresBlobStorage] = None,
        provider_override: Optional[str] = None,
    ):
        self.local_storage = local_storage or LocalPrivateStorage()
        self.supabase_storage = supabase_storage or SupabasePrivateStorage()
        self.postgres_storage = postgres_storage or PostgresBlobStorage()
        self.provider_override = provider_override

    @property
    def active_provider(self) -> str:
        if self.provider_override:
            return self.provider_override
        if self.supabase_storage.is_configured():
            return PROVIDER_SUPABASE_PRIVATE
        if _get_config_value("DATABASE_URL", ""):
            return PROVIDER_POSTGRES_BLOB
        return PROVIDER_LOCAL_PRIVATE

    def _get_backend(self, provider: Optional[str] = None) -> Any:
        target = provider or self.active_provider
        if target == PROVIDER_SUPABASE_PRIVATE:
            return self.supabase_storage
        if target == PROVIDER_POSTGRES_BLOB:
            return self.postgres_storage
        if target == PROVIDER_LOCAL_PRIVATE:
            return self.local_storage
        raise StorageError(f"Unknown storage provider: '{target}'.")

    def save_file(
        self,
        application_id: str,
        slot_key: str,
        filename: str,
        file_bytes: bytes,
        mime_type: str = "",
    ) -> Dict[str, Any]:
        provider = self.active_provider
        if is_production_environment() and provider == PROVIDER_LOCAL_PRIVATE:
            raise StorageError(
                "Ephemeral local storage is disabled in production. "
                "Configure Supabase Private Storage or DATABASE_URL PostgreSQL storage."
            )
        backend = self._get_backend(provider)
        # Never catch and silently fall back to local storage on cloud errors
        return backend.save_file(application_id, slot_key, filename, file_bytes, mime_type=mime_type)

    def get_file(
        self,
        storage_key: str,
        storage_provider: Optional[str] = None,
        fallback_blob: Optional[bytes] = None,
        fallback_path: Optional[str] = None,
        expected_checksum: Optional[str] = None,
    ) -> Optional[bytes]:
        data: Optional[bytes] = None
        if storage_key:
            provider = storage_provider or self.active_provider
            backend = self._get_backend(provider)
            data = backend.get_file(storage_key)

        if data is None and fallback_blob is not None:
            data = bytes(fallback_blob) if isinstance(fallback_blob, (memoryview, bytearray)) else bytes(fallback_blob)

        if data is None and fallback_path:
            fpath = os.path.abspath(str(fallback_path))
            if os.path.isfile(fpath):
                try:
                    with open(fpath, "rb") as f:
                        data = f.read()
                except OSError:
                    data = None

        if data is not None and expected_checksum:
            if not verify_checksum(data, expected_checksum):
                raise StorageError(
                    f"Checksum verification failed for storage_key '{storage_key}'."
                )
        return data

    def delete_file(self, storage_key: str, storage_provider: Optional[str] = None) -> bool:
        if not storage_key:
            return False
        backend = self._get_backend(storage_provider)
        return backend.delete_file(storage_key)

    def file_exists(
        self,
        storage_key: str,
        storage_provider: Optional[str] = None,
        fallback_blob: Optional[bytes] = None,
        fallback_path: Optional[str] = None,
    ) -> bool:
        if storage_key:
            backend = self._get_backend(storage_provider)
            if backend.file_exists(storage_key):
                return True
        if fallback_blob is not None:
            return True
        if fallback_path and os.path.isfile(str(fallback_path)):
            return True
        return False

    def get_file_metadata(self, storage_key: str, storage_provider: Optional[str] = None) -> Dict[str, Any]:
        backend = self._get_backend(storage_provider)
        return backend.get_file_metadata(storage_key)

    def check_storage_health(self) -> Dict[str, Any]:
        provider = self.active_provider
        if is_production_environment() and provider == PROVIDER_LOCAL_PRIVATE:
            return {
                "healthy": False,
                "provider": provider,
                "ephemeral": True,
                "message": (
                    "Production environment detected without cloud storage "
                    "(configure SUPABASE_* or DATABASE_URL)."
                ),
            }
        backend = self._get_backend(provider)
        health = backend.check_health()
        health["active_provider"] = provider
        return health


def get_storage_manager(provider_override: Optional[str] = None) -> StorageManager:
    return StorageManager(provider_override=provider_override)


def save_file(
    application_id: str,
    slot_key: str,
    filename: str,
    file_bytes: bytes,
    mime_type: str = "",
) -> Dict[str, Any]:
    return get_storage_manager().save_file(
        application_id=application_id,
        slot_key=slot_key,
        filename=filename,
        file_bytes=file_bytes,
        mime_type=mime_type,
    )


def get_file(
    storage_key: str,
    storage_provider: Optional[str] = None,
    fallback_blob: Optional[bytes] = None,
    fallback_path: Optional[str] = None,
    expected_checksum: Optional[str] = None,
) -> Optional[bytes]:
    return get_storage_manager().get_file(
        storage_key=storage_key,
        storage_provider=storage_provider,
        fallback_blob=fallback_blob,
        fallback_path=fallback_path,
        expected_checksum=expected_checksum,
    )


def delete_file(storage_key: str, storage_provider: Optional[str] = None) -> bool:
    return get_storage_manager().delete_file(storage_key=storage_key, storage_provider=storage_provider)


def file_exists(
    storage_key: str,
    storage_provider: Optional[str] = None,
    fallback_blob: Optional[bytes] = None,
    fallback_path: Optional[str] = None,
) -> bool:
    return get_storage_manager().file_exists(
        storage_key=storage_key,
        storage_provider=storage_provider,
        fallback_blob=fallback_blob,
        fallback_path=fallback_path,
    )


def get_file_metadata(storage_key: str, storage_provider: Optional[str] = None) -> Dict[str, Any]:
    return get_storage_manager().get_file_metadata(storage_key=storage_key, storage_provider=storage_provider)


def check_storage_health() -> Dict[str, Any]:
    return get_storage_manager().check_storage_health()
