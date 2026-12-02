# VendorFlow AI — Production Database, Private Storage & OCR Deployment Guide

This guide documents the configuration required to run **VendorFlow AI** on **Streamlit Community Cloud**, **Render**, or **Docker** with persistent PostgreSQL storage, durable private document storage, and hybrid PDF/image OCR.

---

## 1. Environment Variables & Streamlit Secrets

Set these values in **Streamlit Cloud → App Settings → Secrets** (TOML format) or as **Render / Docker Environment Variables**.

### Database (PostgreSQL)

| Variable | Required in Prod | Description |
|---|---|---|
| `DATABASE_URL` | **Yes** | PostgreSQL connection URI (`postgresql://user:pass@host:5432/dbname`). When unset (local development & `pytest`), VendorFlow automatically falls back to SQLite (`data/vendor_onboarding.db`). |

### Private Document Storage (Supabase Private Bucket or PostgreSQL Fallback)

| Variable | Required in Prod | Description |
|---|---|---|
| `SUPABASE_URL` | Recommended | Base URL of your Supabase project (e.g. `https://xyzcompany.supabase.co`). |
| `SUPABASE_SERVICE_ROLE_KEY` | Recommended | Server-side Supabase service role key used strictly on the backend for private bucket uploads/downloads. **Never expose to client browsers or commit to git.** |
| `SUPABASE_STORAGE_BUCKET` | Recommended | Name of a **private** Supabase Storage bucket (default: `vendor-documents`). Public buckets are rejected by `SupabasePrivateStorage`. |

> **Fallback & Production Safety:**
> - If `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and `SUPABASE_STORAGE_BUCKET` are configured, documents are stored in the private Supabase bucket with SHA-256 checksum verification (`storage_provider = "supabase_private"`).
> - If Supabase is not configured but `DATABASE_URL` is set, documents are stored as `BYTEA` blobs in PostgreSQL (`storage_provider = "postgres_blob"`).
> - In production (`STREAMLIT_SHARING_MODE`, `RENDER`, or `DATABASE_URL` set), `StorageManager` **never silently falls back to ephemeral local disk** and raises an explicit `StorageError` if cloud storage is misconfigured or unreachable.

### Hybrid OCR Configuration (RapidOCR + PyMuPDF + pypdf)

| Variable | Default | Description |
|---|---|---|
| `OCR_ENABLED` | `true` | Enable/disable RapidOCR processing (`true` / `false`). |
| `OCR_DPI` | `300` | Render DPI used by PyMuPDF (`fitz`) when rasterizing PDF pages for OCR. |
| `OCR_MAX_PAGES` | `10` | Maximum number of PDF pages processed per document (`PARTIALLY_EXTRACTED` is flagged if a document exceeds this limit). |
| `OCR_LANGUAGE` | `en` | OCR language identifier recorded in extraction diagnostics. |
| `OCR_DEBUG` | `false` | Enable verbose debug logging for OCR engine initialization and page stats (never logs extracted document text). |

### AI Extraction (Optional)

| Variable | Default | Description |
|---|---|---|
| `GROQ_API_KEY` | `""` | Optional Groq Vision/LLM API key (resolved from env, `st.secrets`, or ephemeral session input). |
| `GEMINI_API_KEY` | `""` | Optional Google Gemini API key (resolved from env, `st.secrets`, or ephemeral session input). |

---

## 2. Example `.streamlit/secrets.toml`

```toml
DATABASE_URL = "postgresql://postgres:<password>@db.<project>.supabase.co:5432/postgres"

SUPABASE_URL = "https://<project>.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "eyJ..."
SUPABASE_STORAGE_BUCKET = "vendor-documents"

OCR_ENABLED = "true"
OCR_DPI = "300"
OCR_MAX_PAGES = "10"
OCR_LANGUAGE = "en"
OCR_DEBUG = "false"

# Optional AI extraction keys
GROQ_API_KEY = "gsk_..."
GEMINI_API_KEY = "AIza..."
```

---

## 3. Verification & Migration

- **Settings Health Check**: Sign in as **Admin** and open **Settings → Database, Storage & OCR Health** to inspect live `check_storage_health()` and `get_ocr_engine_diagnostics()` status.
- **Migrating Existing Documents**: After configuring `SUPABASE_*` or `DATABASE_URL`, run the idempotent migration helper to move existing local/blob documents into your target private backend with SHA-256 readback verification:
  ```python
  from database import migrate_existing_documents_to_storage
  summary = migrate_existing_documents_to_storage()
  print(summary)
  ```
- **Supported Formats & Limits**: `PDF`, `PNG`, `JPG`, `JPEG` up to `10 MB`, stored under UUID + SHA-256 relative keys (`<app_id>/<slot_key>/<uuid>_<hash>.<ext>`) with path-traversal protection.
