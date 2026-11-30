# 🛡️ VendorFlow AI — Intelligent Vendor Onboarding & Verification Platform

Enterprise procurement platform automating vendor onboarding from registration and document ingestion through AI-assisted extraction, deterministic business validation, duplicate detection, decisioning, and SQLite audit logging.

---

## ⚡ Quick Start

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
2. *(Optional)* **Configure Google Gemini API key** (for AI document extraction & follow-up drafting):
   ```powershell
   $env:GEMINI_API_KEY="your_api_key_here"
   ```
   *(Or enter it securely on the **Settings** page at runtime. If unconfigured, deterministic validation still runs and AI extraction failures are recorded honestly without fabricating results.)*
3. **Launch the application** (or double-click `start_app.bat`):
   ```bash
   python -m streamlit run app.py
   ```
4. **Run automated tests:**
   ```bash
   python -m pytest -v
   ```

---

## 🏗️ Architecture

- `app.py` — Enterprise SaaS shell & sidebar navigation (`Dashboard`, `New Application`, `Applications`, `Vendor Directory`, `Analytics`, `Settings`)
- `config.py` — Supported countries, categories, document rules, and secure credential resolution
- `database.py` — SQLite persistence across 6 tables (`vendors`, `vendor_applications`, `uploaded_documents`, `validation_results`, `processing_logs`, `decision_history`) with masked bank account numbers
- `modules/` — Modular backend:
  - `vendor_registration.py`, `document_processor.py`, `gemini_extractor.py`, `document_classifier.py`
  - `validation_engine.py`, `duplicate_detector.py`, `decision_engine.py`, `communication_generator.py`
  - `workflow_processor.py` (11-stage live pipeline), `audit_logger.py`, `ui_components.py`, `seed_data.py`
- `pages/` — 6 interactive procurement pages
- `tests/` — Pytest suite (`test_validation.py`, `test_duplicates.py`, `test_decision_engine.py`)
