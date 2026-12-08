# MedRelay Deployment & Reproducible Demo Guide

## 1. Clean Environment & PostgreSQL Setup

1. Create and activate a Python 3.12+ virtual environment:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Provision PostgreSQL (PostgreSQL 15+ recommended):
   ```sql
   CREATE USER medrelay_user WITH PASSWORD 'replace-with-strong-password';
   CREATE DATABASE medrelay OWNER medrelay_user;
   ```
3. Copy `.env.example` to `.env` and configure:
   - `DJANGO_SECRET_KEY` (required when `DJANGO_DEBUG=False`)
   - `DJANGO_DEBUG=False` for production (or `True` for local dev)
   - `MEDRELAY_PRIVATE_DEPLOYMENT=True` for production (requires login on all operational pages; `False` for local demo)
   - `DJANGO_ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`
   - `DB_ENGINE=postgresql`, `DB_NAME=medrelay`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
   - `MEDRELAY_REFERENCE_DATE=2026-12-07` (for dataset validation) or `today` (for live operations)
   - `AI_ENABLED=True`, `AI_PROVIDER=groq` (or `gemini`), `AI_API_KEY=...`, `AI_MODEL=...`
4. Apply migrations and collect static files:
   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```
5. Create an administrator account and grant `UserFacilityAccess` for facility-scoped users in `/admin/`:
   ```bash
   python manage.py createsuperuser
   ```
6. Start the production WSGI server (`Procfile`) and verify `/health/`:
   ```bash
   gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 120
   ```

## 2. Reproducible 12-Step Demo Workflow

> **Read-only analysis commands** only inspect data and print summaries; **persisting commands** write model records idempotently without modifying `Inventory` stock balances.

1. **Environment check**: `python manage.py check` *(read-only)*
2. **Database migrations**: `python manage.py migrate` *(schema)*
3. **Dataset import**: `python manage.py import_medrelay_data` *(persists 8 CSV datasets idempotently)*
4. **Consumption analysis**: `python manage.py analyse_consumption_data` *(read-only)*
5. **Model training & evaluation**: `python manage.py train_forecasting_models` *(trains & persists `ModelEvaluation` + `best_model.joblib`)*
6. **Demand forecast generation**: `python manage.py generate_demand_forecasts` *(persists 18,000 `ForecastResult` rows)*
7. **Stockout prediction generation**: `python manage.py generate_stockout_predictions` *(persists 600 `StockoutPrediction` rows)*
8. **Redistribution analysis**: `python manage.py analyse_redistribution_opportunities` *(read-only)*
9. **Redistribution proposal generation**: `python manage.py generate_redistribution_proposals` *(persists `RedistributionProposal` rows; does not alter inventory)*
10. **Procurement analysis**: `python manage.py analyse_procurement_requirements` *(read-only)*
11. **Procurement recommendation generation**: `python manage.py generate_procurement_recommendations` *(persists `ProcurementRecommendation` rows; does not create POs)*
12. **AI provider verification**: `python manage.py test_ai_provider` *(read-only connectivity check)*

### Reference Demo Identifiers (Snapshot `2026-12-07`)
- **Critical Shortage (`F009` / `M002`)**: Bhavani Riverside Government Hospital (`F009`) has `209` usable units (`220 - 11` reserved) vs. `334` safety stock; projected stockout `2026-12-09` before PO `PO02040` (`2026-12-13`).
- **Redistribution (`RED00029`: `F008 -> F009`, `M011`)**: `3,442` units allocated FEFO from batch `M011-2401-00871` (expiring `2027-01-15`).
- **Procurement (`PRC00228`: `F010` / `M005`)**: `10` usable units, `0` transferable surplus across network, `199` units recommended from `S002` (`INR 5,828.71`, delivery `2026-12-11`).
