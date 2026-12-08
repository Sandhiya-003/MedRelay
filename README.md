# MedRelay

**"The right medicine. The right place. The right time."**

MedRelay is a healthcare medicine supply-chain intelligence and decision-support platform built with Django, Python, Scikit-learn, and Tailwind CSS. It helps healthcare supply-chain administrators monitor batch-level inventory, predict upcoming stockouts, recommend safe FEFO inter-facility redistribution, plan external procurement, and review grounded operational explanations.

**Why this engineering approach matters:**
- **Deterministic accounting + ML separation**: Machine learning predicts daily demand only; stockouts, donor surpluses, FEFO batch allocations, and procurement deficits use auditable arithmetic.
- **Human-in-the-loop safety**: Generating or approving recommendations never alters stock or places orders; physical stock changes require permission-gated `transaction.atomic()` + `select_for_update()` workflows.
- **Grounded, fail-safe AI**: Explanations use verified database context cached in `AIExplanationRecord`, enforce `UserFacilityAccess` isolation, and fall back deterministically when `AI_ENABLED=False`.

> **Current Verification Status (`v1.0-rc1`):** Local/demo release candidate verified on SQLite (`db.sqlite3`) with `30/30` passing automated tests (mocked external AI calls), `600/600` inventory-to-batch reconciliation (`0` mismatches), and `262,600+` synthetic seed records (`as_of = 2026-12-07`, `seed = 42`). Live PostgreSQL concurrency and live Groq/Gemini API verification remain pending.

---

## Problem Statement

Healthcare networks frequently experience simultaneous **stockouts** at high-demand clinics and **overstock / expiry wastage** at other facilities due to:
- Fragmented, facility-siloed inventory visibility.
- Reactive ordering without forward-looking demand forecasts.
- Lack of batch-level FEFO (First Expiry, First Out) coordination between surplus and deficit sites.
- Unclear supplier trade-offs across lead time, minimum order quantity (MOQ), price, and delivery reliability.

## How MedRelay Addresses This

MedRelay separates **deterministic inventory accounting** from **ML demand forecasting** and **optional LLM explanation**, ensuring every operational recommendation is auditable, reproducible, and gated by human approval:

1. **Inventory & Batch Monitoring**: Tracks usable stock (`current_stock - reserved_stock`), excludes expired and quarantined batches, and monitors 30/60/90-day expiry windows.
2. **Demand Forecasting**: Trains and evaluates `MovingAverageBaseline`, `LinearRegression`, and `RandomForestRegressor` (with optional `XGBRegressor`) on chronological holdout splits using leak-free lag and rolling features.
3. **Stockout Risk Prediction**: Runs a deterministic 30-day day-by-day inventory balance simulation incorporating reserved stock, safety stock, forecasted demand, and confirmed incoming purchase orders.
4. **Medicine Redistribution Recommendations**: Matches safe donor surpluses with projected recipient shortages using exact medicine compatibility, FEFO batch allocation, minimum shelf life at arrival (`>= 14` days), and `TransportRoute` feasibility without double-allocating donor stock.
5. **Intelligent Procurement Planning**: Evaluates unresolved deficits after approved/dispatched redistribution, ranks eligible suppliers with historical supply evidence, respects MOQs, and estimates total cost.
6. **AI-Assisted Decision Explanations**: Generates cached, traceable explanations (`AIExplanationRecord`) grounded strictly in verified database context, with automatic deterministic fallback when `AI_ENABLED=False` or when a provider times out.
7. **Read-Only Operational Assistant**: Controlled query-routing assistant (`/assistant/`) scoped by `UserFacilityAccess` that answers operational questions without executing arbitrary SQL or mutating inventory.
8. **Inventory Reconciliation**: Non-mutating reconciliation service (`reconcile_inventory_and_batches`) verifying `Inventory` balances against `MedicineBatch` totals.

---

## Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Backend | Python 3.12, Django `6.1.4` | Modular web framework, ORM, migrations, auth, permissions |
| Primary DB (Target) | PostgreSQL (`psycopg2-binary 2.9.13`) | Production relational storage, `select_for_update()` row locking |
| Local Dev DB | SQLite (`db.sqlite3`) | Zero-setup local development and automated test execution |
| Forecasting | `scikit-learn 1.9.1`, `pandas 3.1.2`, `numpy 2.5.5`, `joblib 1.6.0` | Chronological feature engineering, model evaluation, multi-step forecasts |
| Frontend | Django Templates, Tailwind CSS, HTMX `2.0.4`, Chart.js `4.4.7`, Vanilla JS | Server-rendered enterprise UI and interactive charts |
| AI Integration | Groq / Gemini REST (`urllib.request`) | Optional natural-language explanations with deterministic fallback |
| Production Serving | `whitenoise 6.12.0`, `gunicorn 27.0.1` | Static asset serving and WSGI application server |

---

## System Architecture

MedRelay is organized into eight modular Django applications:
- `core`: Unified Supply Overview dashboard, Operational Assistant (`/assistant/`), CSV seed importer, `AIExplanationRecord`, and AI services (`core/services/ai/`).
- `accounts`: `UserFacilityAccess` model and fail-closed facility-level access enforcement (`accounts/services.py`).
- `facilities`: `Facility` master records (`F001`–`F015`).
- `medicines`: `Medicine` master catalog (`M001`–`M040`), detail views, and permission-protected Add Medicine form.
- `inventory`: `Inventory` and `MedicineBatch` models, FEFO expiry monitor, and `reconcile_inventory_and_batches`.
- `forecasting`: `ConsumptionHistory` (258,000 rows), `ModelEvaluation`, `ForecastResult`, `StockoutPrediction`, and ML/stockout services.
- `redistribution`: `TransportRoute`, `RedistributionProposal`, `RedistributionProposalItem`, `RedistributionAuditLog`, matching engine, and approval/dispatch/receipt lifecycle.
- `procurement`: `Supplier`, `PurchaseOrder`, `ProcurementRecommendation`, `ProcurementAuditLog`, supplier ranking, and PO conversion workflow.

For detailed layer descriptions, workflows, and release documentation:
- [Repository Guide](docs/repository_guide.md)
- [System Architecture](docs/architecture.md) & [Mermaid Diagrams](docs/diagrams.md)
- [Technical Explanation](docs/technical_explanation.md) & [Project Pitch](docs/project_pitch.md)
- [Demo Script](docs/demo_script.md) & [Screenshot Guide](docs/screenshot_guide.md)
- [Deployment Guide](DEPLOYMENT.md), [Release Candidate Report](docs/release_candidate.md), & [v1.0-rc1 Release Notes](docs/v1.0-rc1-release-notes.md)
- [Changelog](CHANGELOG.md) & [GitHub Release Checklist](docs/github_release_checklist.md)

---

## Installation & Configuration

1. **Clone and create virtual environment**:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**:
   Copy `.env.example` to `.env`:
   - `DB_ENGINE=postgresql` (or `sqlite3` for local preview)
   - `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
   - `MEDRELAY_REFERENCE_DATE=2026-12-07` (snapshot date for reproducible validation, or `today` for live operations)
   - `AI_ENABLED=False` (set `True` with `AI_PROVIDER=groq|gemini`, `AI_API_KEY`, `AI_MODEL` for live LLM explanations)

3. **Run migrations and collect static files**:
   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

---

## Exact Command Sequence (Import & Intelligence Pipeline)

```bash
# 1. Import the 8 synthetic CSVs from data/seed/ (idempotent; supports --dry-run)
python manage.py import_medrelay_data

# 2. Analyse 258,000 historical consumption rows (read-only)
python manage.py analyse_consumption_data

# 3. Train & evaluate forecasting models chronologically
python manage.py train_forecasting_models

# 4. Generate 30-day non-negative demand forecasts (18,000 rows)
python manage.py generate_demand_forecasts

# 5. Compute deterministic day-by-day stockout predictions (600 pairs)
python manage.py generate_stockout_predictions

# 6. Analyse & generate redistribution proposals (does not mutate inventory)
python manage.py analyse_redistribution_opportunities
python manage.py generate_redistribution_proposals

# 7. Analyse & generate procurement recommendations (does not create POs)
python manage.py analyse_procurement_requirements
python manage.py generate_procurement_recommendations

# 8. Optional: verify live AI provider connectivity
python manage.py test_ai_provider

# 9. Start the development server
python manage.py runserver
```

---

## Running Automated Tests

```bash
python manage.py test core forecasting redistribution procurement
```

Latest verified result: **`Ran 30 tests in 10.287s` — `OK`** (covering models, chronological splits, no future leakage, stockout clamping, FEFO batch allocation, double-allocation prevention, approval/dispatch/receipt atomicity, procurement revalidation, `MEDRELAY_PRIVATE_DEPLOYMENT` modes, `/health/`, mocked AI providers, deterministic fallbacks, and facility-level access control).

---

## Demo Workflow Reference Identifiers (`as_of = 2026-12-07`)

- **Supply Overview Dashboard**: `/`
- **Critical Stockout (`F009` / `M002`)**: `/predictions/F009/M002/` — `209` usable units vs. `334` safety stock, projected stockout `2026-12-09` (`2` days), PO `PO02040` (`2,210` units) arriving `2026-12-13` (after stockout).
- **Redistribution Proposal (`RED00029`)**: `/redistribution/RED00029/` — `F008 -> F009` for `3,442` units of `M011` allocated FEFO from batch `M011-2401-00871` (expiring `2027-01-15`, `37` days shelf life at arrival).
- **Procurement Recommendation (`PRC00228`)**: `/procurement/PRC00228/` — `F010` / `M005`, `10` usable units, `0` transferable surplus across network, `199` units recommended from `S002` (`INR 5,828.71`, expected `2026-12-11`).
- **Operational Assistant**: `/assistant/` (requires login; scoped by `UserFacilityAccess`).

---

## Performance Measurements (Phase 6, SQLite, 258k Consumption Rows)

| Operation / Endpoint | Measured Time |
|---|---|
| Supply Overview Dashboard (`/`) | `246.2 ms` |
| Medicine Search (`/medicines/?q=Amoxicillin`) | `5.9 ms` |
| Inventory Filtering (`/inventory/?status=Critical`) | `8.4 ms` |
| Expiry Monitor (`/inventory/expiry-monitor/?expiry_window=30d`) | `10.6 ms` |
| Procurement CSV Export (`/procurement/export/?risk=Critical`) | `8.9 ms` |
| Operational Assistant Query | `4.8 ms` |
| `generate_forecasts` (600 pairs x 30 days) | `2,286.4 ms` |
| `generate_stockout_predictions` (600 pairs) | `459.8 ms` |
| `analyse_opportunities` (redistribution) | `98.7 ms` |
| `analyse_requirements` (procurement) | `125.0 ms` |

---

## Limitations & Future Work

- **Synthetic Data Only**: All 262,600+ records in `data/seed/` are synthetic (`seed=42`).
- **PostgreSQL & Live LLM Pending**: Local PostgreSQL / Docker Desktop and live Groq/Gemini API keys were not active in this environment; live verification on both remains pending.
- **Future Roadmap**: Live PostgreSQL concurrency validation, Google OR-Tools multi-objective optimization, forecast uncertainty intervals, and strict private-view authentication. See [docs/limitations_and_roadmap.md](docs/limitations_and_roadmap.md) and [DEPLOYMENT.md](DEPLOYMENT.md).
