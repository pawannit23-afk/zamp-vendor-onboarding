"""
Dual database layer for VendorFlow AI (PostgreSQL via DATABASE_URL + SQLite fallback).
Manages all core tables (vendors, vendor_applications, uploaded_documents,
validation_results, processing_logs, decision_history, app_settings,
and vendor_invitations) with transactional integrity and bank-account masking.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Generator, List, Optional

try:
    import psycopg2
    import psycopg2.extras
except ImportError:  # pragma: no cover - optional when running SQLite-only locally
    psycopg2 = None  # type: ignore[assignment]

from config import DATA_DIR, DB_PATH, DEFAULT_SETTINGS


def utc_now_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def mask_account_number(account_number: str) -> str:
    """Masks sensitive bank account numbers, retaining only the last 4 digits."""
    cleaned = "".join(ch for ch in str(account_number or "") if ch.isalnum())
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "*" * len(cleaned)
    return ("*" * (len(cleaned) - 4)) + cleaned[-4:]


_INITIALIZED_DBS: set[str] = set()
DB_REVISION: int = 0


def get_db_revision() -> int:
    """Returns monotonic counter incremented on every DB write for zero-stale caching."""
    return DB_REVISION


def _bump_revision() -> None:
    global DB_REVISION
    DB_REVISION += 1


def get_database_url() -> str:
    """Returns normalized PostgreSQL connection URL from DATABASE_URL, or empty string."""
    url = os.getenv("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def is_postgres_enabled(db_path: str = DB_PATH) -> bool:
    """Uses PostgreSQL only when DATABASE_URL is set and targeting the default DB_PATH."""
    if not get_database_url():
        return False
    try:
        return os.path.abspath(db_path) == os.path.abspath(DB_PATH)
    except Exception:
        return db_path == DB_PATH


def _translate_qmarks(sql: str) -> str:
    """Replaces SQLite '?' placeholders with PostgreSQL '%s' outside single-quoted literals."""
    out: List[str] = []
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _split_sql_statements(script: str) -> List[str]:
    """Splits a SQL script on semicolons outside single-quoted literals."""
    stmts: List[str] = []
    buf: List[str] = []
    in_quote = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if ch == "'":
            buf.append(ch)
            if in_quote and i + 1 < n and script[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class _PgCursorWrapper:
    """Thin wrapper over psycopg2 RealDictCursor matching sqlite3.Cursor methods used here."""

    def __init__(self, cur: Any):
        self._cur = cur

    @property
    def rowcount(self) -> int:
        return int(self._cur.rowcount)

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> List[Any]:
        return self._cur.fetchall()


class _PgConnectionWrapper:
    """Thin wrapper over psycopg2 connection matching sqlite3.Connection methods used here."""

    def __init__(self, conn: Any):
        self._conn = conn

    def execute(self, sql: str, params: Any = None) -> _PgCursorWrapper:
        pg_sql = _translate_qmarks(sql)
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        if params is None:
            cur.execute(pg_sql)
        else:
            cur.execute(pg_sql, tuple(params) if not isinstance(params, tuple) else params)
        return _PgCursorWrapper(cur)

    def executescript(self, script: str) -> None:
        cur = self._conn.cursor()
        for stmt in _split_sql_statements(script):
            cur.execute(stmt)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


@contextmanager
def get_connection(db_path: str = DB_PATH) -> Generator[Any, None, None]:
    if is_postgres_enabled(db_path):
        if psycopg2 is None:
            raise RuntimeError("psycopg2-binary is required when DATABASE_URL is configured.")
        conn = _PgConnectionWrapper(psycopg2.connect(get_database_url()))
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _schema_ddl(pg_mode: bool) -> str:
    pk_auto = "SERIAL PRIMARY KEY" if pg_mode else "INTEGER PRIMARY KEY AUTOINCREMENT"
    blob_type = "BYTEA" if pg_mode else "BLOB"
    return f"""
            CREATE TABLE IF NOT EXISTS vendors (
                vendor_id TEXT PRIMARY KEY,
                legal_name TEXT NOT NULL,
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
                onboarding_status TEXT DEFAULT 'APPROVED',
                is_sample INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vendor_applications (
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
                ai_extraction_json TEXT DEFAULT '{{}}',
                followup_subject TEXT DEFAULT '',
                followup_message TEXT DEFAULT '',
                followup_ready INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS uploaded_documents (
                id {pk_auto},
                application_id TEXT NOT NULL,
                slot_key TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size_bytes INTEGER DEFAULT 0,
                storage_path TEXT DEFAULT '',
                file_blob {blob_type},
                upload_status TEXT DEFAULT 'Uploaded',
                classified_type TEXT DEFAULT 'Unrecognized Document',
                extraction_status TEXT DEFAULT 'Pending',
                review_status TEXT DEFAULT 'Pending Review',
                extracted_text TEXT DEFAULT '',
                is_readable INTEGER DEFAULT 1,
                uploaded_at TEXT NOT NULL,
                FOREIGN KEY (application_id) REFERENCES vendor_applications(application_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS validation_results (
                id {pk_auto},
                application_id TEXT NOT NULL,
                validation_name TEXT NOT NULL,
                result TEXT NOT NULL,
                explanation TEXT NOT NULL,
                evidence TEXT DEFAULT '',
                suggested_action TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (application_id) REFERENCES vendor_applications(application_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS processing_logs (
                id {pk_auto},
                application_id TEXT NOT NULL,
                stage_number INTEGER NOT NULL,
                stage_name TEXT NOT NULL,
                status TEXT NOT NULL,
                execution_timestamp TEXT NOT NULL,
                duration_ms REAL DEFAULT 0.0,
                description TEXT DEFAULT '',
                details TEXT DEFAULT '',
                error_message TEXT DEFAULT '',
                FOREIGN KEY (application_id) REFERENCES vendor_applications(application_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS decision_history (
                id {pk_auto},
                application_id TEXT NOT NULL,
                previous_status TEXT DEFAULT '',
                new_status TEXT NOT NULL,
                decision_source TEXT DEFAULT 'Automated Rule Engine',
                reviewer_name TEXT DEFAULT 'System',
                reason TEXT NOT NULL,
                override_flag INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (application_id) REFERENCES vendor_applications(application_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vendor_invitations (
                token TEXT PRIMARY KEY,
                vendor_name TEXT DEFAULT '',
                vendor_email TEXT DEFAULT '',
                status TEXT DEFAULT 'ACTIVE',
                application_id TEXT DEFAULT '',
                created_by TEXT DEFAULT 'Admin',
                created_at TEXT NOT NULL,
                used_at TEXT DEFAULT ''
            );
            """


def init_db(db_path: str = DB_PATH) -> None:
    """Creates all required tables once per process per database target (PostgreSQL or SQLite)."""
    pg_mode = is_postgres_enabled(db_path)
    if pg_mode:
        cache_key = f"pg::{get_database_url()}"
        if cache_key in _INITIALIZED_DBS:
            return
    else:
        cache_key = os.path.abspath(db_path)
        if cache_key in _INITIALIZED_DBS and os.path.exists(cache_key):
            return
        os.makedirs(os.path.dirname(cache_key), exist_ok=True)

    with get_connection(db_path) as conn:
        conn.executescript(_schema_ddl(pg_mode))
        if pg_mode:
            conn.execute("ALTER TABLE uploaded_documents ADD COLUMN IF NOT EXISTS file_blob BYTEA")
        else:
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(uploaded_documents)").fetchall()
            }
            if "file_blob" not in cols:
                conn.execute("ALTER TABLE uploaded_documents ADD COLUMN file_blob BLOB")
    _INITIALIZED_DBS.add(cache_key)


def get_setting(key: str, default: Any = None, db_path: str = DB_PATH) -> Any:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
        if row:
            try:
                return json.loads(row["value_json"])
            except Exception:
                return default
    return DEFAULT_SETTINGS.get(key, default)


def save_setting(key: str, value: Any, db_path: str = DB_PATH) -> None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), utc_now_str()),
        )
    _bump_revision()


def upsert_application(app_data: Dict[str, Any], db_path: str = DB_PATH) -> str:
    """Inserts or updates a vendor application, masking any raw bank account number."""
    init_db(db_path)
    now = utc_now_str()
    app_id = app_data["application_id"]
    raw_acct = app_data.get("account_number", "")
    masked_acct = app_data.get("account_number_masked") or mask_account_number(raw_acct)

    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT created_at FROM vendor_applications WHERE application_id = ?", (app_id,)
        ).fetchone()
        created_at = existing["created_at"] if existing else app_data.get("created_at", now)

        conn.execute(
            """
            INSERT INTO vendor_applications (
                application_id, submission_method, legal_name, trade_name, business_type,
                country, address, city, state, postal_code, website,
                contact_person, contact_email, contact_phone, vendor_category, description,
                gstin, pan, tax_status, tax_country,
                account_holder_name, bank_name, account_number_masked, ifsc_code, account_type,
                status, processing_status, assigned_reviewer, decision_reason,
                human_review_required, is_sample, ai_extraction_json,
                followup_subject, followup_message, followup_ready, created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(application_id) DO UPDATE SET
                submission_method=excluded.submission_method,
                legal_name=excluded.legal_name,
                trade_name=excluded.trade_name,
                business_type=excluded.business_type,
                country=excluded.country,
                address=excluded.address,
                city=excluded.city,
                state=excluded.state,
                postal_code=excluded.postal_code,
                website=excluded.website,
                contact_person=excluded.contact_person,
                contact_email=excluded.contact_email,
                contact_phone=excluded.contact_phone,
                vendor_category=excluded.vendor_category,
                description=excluded.description,
                gstin=excluded.gstin,
                pan=excluded.pan,
                tax_status=excluded.tax_status,
                tax_country=excluded.tax_country,
                account_holder_name=excluded.account_holder_name,
                bank_name=excluded.bank_name,
                account_number_masked=excluded.account_number_masked,
                ifsc_code=excluded.ifsc_code,
                account_type=excluded.account_type,
                status=excluded.status,
                processing_status=excluded.processing_status,
                assigned_reviewer=excluded.assigned_reviewer,
                decision_reason=excluded.decision_reason,
                human_review_required=excluded.human_review_required,
                is_sample=excluded.is_sample,
                ai_extraction_json=excluded.ai_extraction_json,
                followup_subject=excluded.followup_subject,
                followup_message=excluded.followup_message,
                followup_ready=excluded.followup_ready,
                updated_at=excluded.updated_at
            """,
            (
                app_id,
                app_data.get("submission_method", "Structured Form"),
                app_data.get("legal_name", ""),
                app_data.get("trade_name", ""),
                app_data.get("business_type", ""),
                app_data.get("country", "India"),
                app_data.get("address", ""),
                app_data.get("city", ""),
                app_data.get("state", ""),
                app_data.get("postal_code", ""),
                app_data.get("website", ""),
                app_data.get("contact_person", ""),
                app_data.get("contact_email", ""),
                app_data.get("contact_phone", ""),
                app_data.get("vendor_category", ""),
                app_data.get("description", ""),
                str(app_data.get("gstin", "")).upper(),
                str(app_data.get("pan", "")).upper(),
                app_data.get("tax_status", ""),
                app_data.get("tax_country", "India"),
                app_data.get("account_holder_name", ""),
                app_data.get("bank_name", ""),
                masked_acct,
                str(app_data.get("ifsc_code", "")).upper(),
                app_data.get("account_type", ""),
                app_data.get("status", "DRAFT"),
                app_data.get("processing_status", "Not Started"),
                app_data.get("assigned_reviewer", "Procurement Queue"),
                app_data.get("decision_reason", ""),
                1 if app_data.get("human_review_required") else 0,
                1 if app_data.get("is_sample") else 0,
                json.dumps(app_data.get("ai_extraction_json", {}))
                if not isinstance(app_data.get("ai_extraction_json"), str)
                else app_data.get("ai_extraction_json", "{}"),
                app_data.get("followup_subject", ""),
                app_data.get("followup_message", ""),
                1 if app_data.get("followup_ready") else 0,
                created_at,
                now,
            ),
        )
    _bump_revision()
    return app_id


def _resolve_doc_blob(doc: Dict[str, Any]) -> Optional[bytes]:
    raw_blob = doc.get("file_blob")
    if raw_blob is None:
        raw_blob = doc.get("file_bytes")
    if raw_blob is None:
        spath = str(doc.get("storage_path") or "").strip()
        if spath and os.path.exists(spath):
            try:
                with open(spath, "rb") as fb:
                    raw_blob = fb.read()
            except OSError:
                raw_blob = None
    if raw_blob is None:
        return None
    if isinstance(raw_blob, memoryview):
        return bytes(raw_blob)
    if isinstance(raw_blob, bytearray):
        return bytes(raw_blob)
    return bytes(raw_blob)


def replace_application_documents(application_id: str, docs: List[Dict[str, Any]], db_path: str = DB_PATH) -> None:
    init_db(db_path)
    now = utc_now_str()
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM uploaded_documents WHERE application_id = ?", (application_id,))
        for doc in docs:
            file_blob = _resolve_doc_blob(doc)
            conn.execute(
                """
                INSERT INTO uploaded_documents (
                    application_id, slot_key, file_name, file_type, file_size_bytes,
                    storage_path, file_blob, upload_status, classified_type, extraction_status,
                    review_status, extracted_text, is_readable, uploaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id,
                    doc.get("slot_key", "other_compliance"),
                    doc.get("file_name", ""),
                    doc.get("file_type", ""),
                    int(doc.get("file_size_bytes", 0)),
                    doc.get("storage_path", ""),
                    file_blob,
                    doc.get("upload_status", "Uploaded"),
                    doc.get("classified_type", "Unrecognized Document"),
                    doc.get("extraction_status", "Pending"),
                    doc.get("review_status", "Pending Review"),
                    doc.get("extracted_text", ""),
                    1 if doc.get("is_readable", True) else 0,
                    doc.get("uploaded_at", now),
                ),
            )
    _bump_revision()


def save_validation_results(application_id: str, results: List[Dict[str, Any]], db_path: str = DB_PATH) -> None:
    init_db(db_path)
    now = utc_now_str()
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM validation_results WHERE application_id = ?", (application_id,))
        for r in results:
            conn.execute(
                """
                INSERT INTO validation_results (
                    application_id, validation_name, result, explanation, evidence, suggested_action, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id,
                    r["validation_name"],
                    r["result"],
                    r["explanation"],
                    r.get("evidence", ""),
                    r.get("suggested_action", ""),
                    now,
                ),
            )
    _bump_revision()


def save_processing_logs(application_id: str, logs: List[Dict[str, Any]], db_path: str = DB_PATH) -> None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM processing_logs WHERE application_id = ?", (application_id,))
        for log in logs:
            conn.execute(
                """
                INSERT INTO processing_logs (
                    application_id, stage_number, stage_name, status,
                    execution_timestamp, duration_ms, description, details, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application_id,
                    int(log["stage_number"]),
                    log["stage_name"],
                    log["status"],
                    log["execution_timestamp"],
                    float(log.get("duration_ms", 0.0)),
                    log.get("description", ""),
                    log.get("details", ""),
                    log.get("error_message", ""),
                ),
            )
    _bump_revision()


def append_decision_history(
    application_id: str,
    previous_status: str,
    new_status: str,
    decision_source: str,
    reviewer_name: str,
    reason: str,
    override_flag: bool = False,
    db_path: str = DB_PATH,
) -> None:
    init_db(db_path)
    with get_connection(db_path) as conn:
        last_row = conn.execute(
            """
            SELECT previous_status, new_status, decision_source, reviewer_name, reason
            FROM decision_history
            WHERE application_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (application_id,),
        ).fetchone()
        if last_row and (
            last_row["previous_status"] == previous_status
            and last_row["new_status"] == new_status
            and last_row["decision_source"] == decision_source
            and last_row["reviewer_name"] == reviewer_name
            and last_row["reason"] == reason
        ):
            return
        conn.execute(
            """
            INSERT INTO decision_history (
                application_id, previous_status, new_status, decision_source,
                reviewer_name, reason, override_flag, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                application_id,
                previous_status,
                new_status,
                decision_source,
                reviewer_name,
                reason,
                1 if override_flag else 0,
                utc_now_str(),
            ),
        )
    _bump_revision()


def promote_application_to_vendor(application_id: str, db_path: str = DB_PATH) -> Optional[str]:
    """Creates or updates an active vendor record when an application is APPROVED."""
    app_row = get_application(application_id, db_path)
    if not app_row:
        return None
    now = utc_now_str()
    with get_connection(db_path) as conn:
        # Check if vendor already exists by GSTIN
        gstin = app_row["gstin"]
        existing = None
        if gstin:
            existing = conn.execute("SELECT vendor_id FROM vendors WHERE gstin = ?", (gstin,)).fetchone()
        if existing:
            vendor_id = existing["vendor_id"]
        else:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM vendors").fetchone()["c"]
            vendor_id = f"VND-{1001 + cnt}"

        conn.execute(
            """
            INSERT INTO vendors (
                vendor_id, legal_name, trade_name, business_type, country,
                address, city, state, postal_code, website,
                contact_person, contact_email, contact_phone, vendor_category, description,
                gstin, pan, tax_status, tax_country,
                account_holder_name, bank_name, account_number_masked, ifsc_code, account_type,
                onboarding_status, is_sample, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(vendor_id) DO UPDATE SET
                onboarding_status=excluded.onboarding_status,
                updated_at=excluded.updated_at
            """,
            (
                vendor_id,
                app_row["legal_name"],
                app_row["trade_name"],
                app_row["business_type"],
                app_row["country"],
                app_row["address"],
                app_row["city"],
                app_row["state"],
                app_row["postal_code"],
                app_row["website"],
                app_row["contact_person"],
                app_row["contact_email"],
                app_row["contact_phone"],
                app_row["vendor_category"],
                app_row["description"],
                app_row["gstin"],
                app_row["pan"],
                app_row["tax_status"],
                app_row["tax_country"],
                app_row["account_holder_name"],
                app_row["bank_name"],
                app_row["account_number_masked"],
                app_row["ifsc_code"],
                app_row["account_type"],
                "APPROVED",
                app_row["is_sample"],
                now,
                now,
            ),
        )
    _bump_revision()
    return vendor_id


def get_application(application_id: str, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM vendor_applications WHERE application_id = ?", (application_id,)
        ).fetchone()
        return dict(row) if row else None


def list_applications(
    status_filter: str = "ALL",
    search_query: str = "",
    include_samples: bool = True,
    db_path: str = DB_PATH,
) -> List[Dict[str, Any]]:
    init_db(db_path)
    query = "SELECT * FROM vendor_applications WHERE 1=1"
    params: List[Any] = []
    if status_filter and status_filter != "ALL":
        query += " AND status = ?"
        params.append(status_filter)
    if not include_samples:
        query += " AND is_sample = 0"
    if search_query.strip():
        q = f"%{search_query.strip().lower()}%"
        query += " AND (LOWER(legal_name) LIKE ? OR LOWER(application_id) LIKE ? OR LOWER(gstin) LIKE ?)"
        params.extend([q, q, q])
    query += " ORDER BY updated_at DESC, created_at DESC"
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def _normalize_doc_row(row: Any) -> Dict[str, Any]:
    d = dict(row)
    blob = d.get("file_blob")
    if isinstance(blob, memoryview):
        d["file_blob"] = bytes(blob)
    elif isinstance(blob, bytearray):
        d["file_blob"] = bytes(blob)
    return d


def get_application_documents(application_id: str, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM uploaded_documents WHERE application_id = ? ORDER BY id ASC",
            (application_id,),
        ).fetchall()
        return [_normalize_doc_row(r) for r in rows]


def get_validation_results(application_id: str, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM validation_results WHERE application_id = ? ORDER BY id ASC",
            (application_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_processing_logs(application_id: str, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM processing_logs WHERE application_id = ? ORDER BY stage_number ASC",
            (application_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_decision_history(application_id: str, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM decision_history WHERE application_id = ? ORDER BY id DESC",
            (application_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def list_vendors(
    search_query: str = "",
    status_filter: str = "ALL",
    category_filter: str = "ALL",
    db_path: str = DB_PATH,
) -> List[Dict[str, Any]]:
    init_db(db_path)
    query = "SELECT * FROM vendors WHERE 1=1"
    params: List[Any] = []
    if status_filter and status_filter != "ALL":
        query += " AND onboarding_status = ?"
        params.append(status_filter)
    if category_filter and category_filter != "ALL":
        query += " AND vendor_category = ?"
        params.append(category_filter)
    if search_query.strip():
        q = f"%{search_query.strip().lower()}%"
        query += " AND (LOWER(legal_name) LIKE ? OR LOWER(gstin) LIKE ? OR LOWER(vendor_id) LIKE ?)"
        params.extend([q, q, q])
    query += " ORDER BY updated_at DESC"
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_all_validation_results(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM validation_results ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


def get_all_processing_logs(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM processing_logs ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


def get_all_documents(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM uploaded_documents ORDER BY id DESC").fetchall()
        return [_normalize_doc_row(r) for r in rows]


def create_vendor_invitation(
    vendor_name: str = "",
    vendor_email: str = "",
    created_by: str = "Admin",
    db_path: str = DB_PATH,
) -> Dict[str, Any]:
    """Creates a single-use vendor onboarding invitation token and returns the persisted row."""
    init_db(db_path)
    token = f"INV-{uuid.uuid4().hex[:10].upper()}"
    now = utc_now_str()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO vendor_invitations (
                token, vendor_name, vendor_email, status, application_id, created_by, created_at, used_at
            ) VALUES (?, ?, ?, 'ACTIVE', '', ?, ?, '')
            """,
            (token, str(vendor_name or "").strip(), str(vendor_email or "").strip(), str(created_by or "Admin"), now),
        )
        row = conn.execute("SELECT * FROM vendor_invitations WHERE token = ?", (token,)).fetchone()
    _bump_revision()
    return dict(row)


def get_vendor_invitation(token: str, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    """Retrieves a vendor invitation record by token, or None if not found."""
    init_db(db_path)
    clean_token = str(token or "").strip()
    if not clean_token:
        return None
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM vendor_invitations WHERE token = ?", (clean_token,)).fetchone()
        return dict(row) if row else None


def mark_invitation_used(token: str, application_id: str, db_path: str = DB_PATH) -> None:
    """Marks a vendor invitation token as USED and links it to the submitted application_id."""
    init_db(db_path)
    clean_token = str(token or "").strip()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE vendor_invitations
            SET status = 'USED', application_id = ?, used_at = ?
            WHERE token = ?
            """,
            (application_id, utc_now_str(), clean_token),
        )
    _bump_revision()


def list_vendor_invitations(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    """Lists all vendor invitations ordered newest first."""
    init_db(db_path)
    order_clause = "created_at DESC" if is_postgres_enabled(db_path) else "created_at DESC, rowid DESC"
    with get_connection(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM vendor_invitations ORDER BY {order_clause}"
        ).fetchall()
        return [dict(r) for r in rows]


def delete_vendor_invitation(token: str, db_path: str = DB_PATH) -> bool:
    """Deletes a vendor invitation record by token and returns True if a row was removed."""
    init_db(db_path)
    clean_token = str(token or "").strip()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM vendor_invitations WHERE token = ?",
            (clean_token,),
        )
        deleted = cur.rowcount > 0
    _bump_revision()
    return deleted


def deactivate_vendor_invitation(token: str, db_path: str = DB_PATH) -> bool:
    """Deactivates an ACTIVE vendor invitation token by setting status to REVOKED."""
    init_db(db_path)
    clean_token = str(token or "").strip()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE vendor_invitations SET status = 'REVOKED' WHERE token = ? AND status = 'ACTIVE'",
            (clean_token,),
        )
        deactivated = cur.rowcount > 0
    if deactivated:
        _bump_revision()
    return deactivated


def reactivate_vendor_invitation(token: str, db_path: str = DB_PATH) -> bool:
    """Reopens a USED or REVOKED vendor invitation token by setting status back to ACTIVE."""
    init_db(db_path)
    clean_token = str(token or "").strip()
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "UPDATE vendor_invitations SET status = 'ACTIVE', used_at = NULL WHERE token = ? AND status IN ('USED', 'REVOKED')",
            (clean_token,),
        )
        reactivated = cur.rowcount > 0
    if reactivated:
        _bump_revision()
    return reactivated
