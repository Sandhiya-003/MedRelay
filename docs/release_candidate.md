# MedRelay Release Candidate Report (v1.0-rc1)

## 1. Release Overview
MedRelay is an AI-assisted healthcare medicine supply-chain intelligence and decision-support platform built with Python `3.12.8`, Django `6.1.4`, Scikit-learn `1.9.1`, Tailwind CSS, HTMX `2.0.4`, and Chart.js `4.4.7`. This document records the Phase 8 hardening, security review, performance benchmarks, and release checklist.

---

## 2. Verified Environment
- **OS / Runtime**: Windows, Python `3.12.8`, virtual environment `.venv`
- **Dependencies**: `pip check` passed (`No broken requirements found`); all packages pinned in `requirements.txt` (`Django==6.1.4`, `whitenoise==6.12.0`, `gunicorn==27.0.1`, `psycopg2-binary==2.9.13`, `scikit-learn==1.9.1`, `pandas==3.1.2`, `numpy==2.5.5`).
- **Migrations & Static Assets**:
  - `manage.py makemigrations --check --dry-run`: `No changes detected`.
  - `manage.py collectstatic --noinput`: `132 static files copied` to `staticfiles/`.
  - `manage.py check`: `0` issues.
  - `manage.py check --deploy` (with `DJANGO_DEBUG=False` and test key): `0` secret/debug/host errors; 1 expected `mail.E001` console-mailer notice and 3 SSL proxy warnings (`W005`, `W008`, `W021`).

---

## 3. Database Verification Status
- **SQLite (`db.sqlite3`)**: **Verified** — all migrations applied, `262,600+` synthetic rows imported idempotently, `reconcile_inventory_and_batches(date(2026, 12, 7))` passed (`600` pairs, `0` mismatches, `1,801,720` active, `6,543` quarantined, `37,762` expired).
- **PostgreSQL**: **Pending** — local PostgreSQL service and Docker Desktop were unavailable in this environment. Live PostgreSQL connection, concurrency (`select_for_update()` under simultaneous dispatch/PO creation), and migration runs remain pending against a live PostgreSQL server.

---

## 4. Security Verification Status
- **Private Deployment Mode**: Added `MEDRELAY_PRIVATE_DEPLOYMENT` (`accounts/middleware.py`: `PrivateDeploymentMiddleware`). When `True`, all operational routes redirect unauthenticated requests (`302` to `/admin/login/`), while `/health/` remains accessible (`200`). When `False` (default local demo), existing demo browsing works.
- **Facility Access Control**: `UserFacilityAccess` (`accounts/services.py`) fails closed for non-superusers across list views, detail URLs (`403` on URL manipulation), action endpoints, and `/assistant/`.
- **Production Hardening (`config/settings.py`)**: `ImproperlyConfigured` guard when `DEBUG=False` without `DJANGO_SECRET_KEY`, `CSRF_TRUSTED_ORIGINS`, `SESSION_COOKIE_HTTPONLY=True`, `X_FRAME_OPTIONS='DENY'`, `SECURE_HSTS_SECONDS`, `SECURE_PROXY_SSL_HEADER`, and structured `LOGGING`.
- **Health Check**: `/health/` returns `{"status": "ok", "database": "connected"}` (`200`) or `503` without exposing credentials.

---

## 5. AI Integration Status
- **Provider & Guardrails**: Groq and Gemini REST clients (`core/services/ai/provider.py`) verified for timeout handling, retry limits, JSON schema validation, API key redaction in logs, prompt-injection guardrails, and deterministic fallback (`AIExplanationRecord`).
- **Live Provider Check (`manage.py test_ai_provider`)**: **Pending** (`AI_ENABLED=False`, no live API key configured; deterministic fallback active).

---

## 6. Test Results
- **Command**: `python manage.py test core forecasting redistribution procurement`
- **Result**: **`Ran 30 tests in 10.287s` — `OK`** (0 failures, 0 errors).
- Covers models, constraints, chronological forecasting, stockout clamping, FEFO allocation, double-allocation prevention, approval/dispatch/receipt atomicity, procurement revalidation, `MEDRELAY_PRIVATE_DEPLOYMENT` (`True`/`False`), `/health/`, facility access isolation, and mocked AI providers.

---

## 7. Performance Measurements (SQLite, 258,000 Consumption Rows)

| Operation / Endpoint | Phase 6 | Phase 8 |
|---|---:|---:|
| Supply Overview Dashboard (`/`) | `246.2 ms` | `352.2 ms` |
| Medicine Search (`/medicines/?q=Amoxicillin`) | `5.9 ms` | `6.0 ms` |
| Inventory Filter (`/inventory/?status=Critical`) | `8.4 ms` | `7.8 ms` |
| Expiry Monitor (`/inventory/expiry-monitor/?expiry_window=30d`) | `10.6 ms` | `12.2 ms` |
| Procurement CSV Export (`/procurement/export/?risk=Critical`) | `8.9 ms` | `6.9 ms` |
| `generate_forecasts` (600 pairs x 30 days) | `2,286.4 ms` | `1,667.3 ms` |
| `generate_stockout_predictions` (600 pairs) | `459.8 ms` | `279.5 ms` |

*Measured locally using Django `Client(HTTP_HOST='127.0.0.1')` and `time.perf_counter()`. Production PostgreSQL timings will differ.*

---

## 8. Deployment Instructions
See [DEPLOYMENT.md](../DEPLOYMENT.md) and `Procfile` (`gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 3 --timeout 120`) with `MEDRELAY_PRIVATE_DEPLOYMENT=True`, `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY`, and `DB_ENGINE=postgresql`.

---

## 9. Known Limitations
1. Synthetic dataset (`seed=42`, `as_of=2026-12-07`).
2. Live PostgreSQL concurrency and migration execution pending.
3. Live Groq/Gemini API verification pending a configured `AI_API_KEY`.
4. `manage.py check --deploy` reports `mail.E001` until an SMTP backend is configured for production email alerts.

---

## 10. Final Release Checklist

| Check | Status | Notes |
|---|---|---|
| Dependency integrity (`pip check`) | **Verified** | 0 broken requirements |
| Migrations consistency (`makemigrations --check`) | **Verified** | 0 pending migrations |
| Static files (`collectstatic --noinput` + WhiteNoise) | **Verified** | 132 files collected |
| Automated regression suite (30 tests) | **Verified** | 30/30 passing in 10.287s |
| Private deployment auth & facility isolation | **Verified** | Tested `True` & `False` modes |
| Health-check endpoint (`/health/`) | **Verified** | HTTP 200 JSON response |
| Inventory-to-batch reconciliation (600 pairs) | **Verified** | 0 mismatches |
| Production deploy check (`check --deploy`) | **Partially verified** | 0 secret/host errors; SMTP & SSL proxy warnings |
| Live PostgreSQL & concurrent locking | **Pending** | Postgres/Docker unavailable locally |
| Live AI provider connectivity | **Pending** | `AI_ENABLED=False` (no live key) |
