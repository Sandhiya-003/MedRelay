# MedRelay System Architecture

## 1. Layered Architecture

MedRelay follows a five-layer modular Django architecture where business calculations reside in reusable Python service modules rather than views or templates.

### Layer 1: Presentation Layer
- **Django Templates (`templates/`)**: Server-rendered HTML extending [templates/base.html](file:///c:/Users/sandh/OneDrive/Desktop/MedRelay/templates/base.html) with reusable partials (`sidebar.html`, `topbar.html`, `pagination.html`, `ai_explanation_card.html`, `icon.html`).
- **Styling & Interactivity**: Tailwind CSS, custom design tokens in `static/css/medrelay.css`, vanilla JavaScript in `static/js/app.js`, Chart.js `4.4.7` for consumption/forecast/stockout charts, and HTMX `2.0.4`.

### Layer 2: Application & Service Layer
Thin Django views delegate domain logic to pure service modules:
- `core/services/ai/`: AI provider client, context builder, decision explainer, recommendation analyser, and operational assistant.
- `accounts/services.py`: `get_authorized_facility_ids`, `enforce_facility_access`, `scope_queryset_to_user_facilities`.
- `inventory/services/reconciliation.py`: `reconcile_inventory_and_batches`.
- `forecasting/services/`: `data_analysis.py`, `forecasting_pipeline.py`, `stockout_engine.py`.
- `redistribution/services/`: `donor_analysis.py`, `recipient_analysis.py`, `batch_allocation.py`, `matching_engine.py`, `redistribution_engine.py`, `redistribution_explanations.py`.
- `procurement/services/`: `supplier_ranking.py`, `requirement_engine.py`, `procurement_workflow.py`.

### Layer 3: Data & ORM Layer
PostgreSQL-compatible Django ORM models with explicit `ForeignKey` (`on_delete=models.PROTECT` for master/ledger integrity), `UniqueConstraint`, `CheckConstraint`, composite indexes, and `transaction.atomic()` + `select_for_update()` for stock-changing workflows.

### Layer 4: Intelligence Layer
- **ML Forecasting**: Scikit-learn `RandomForestRegressor` / `LinearRegression` vs. `MovingAverageBaseline` trained chronologically on causal lag (`1, 7, 14`) and rolling (`7, 14, 30`) features.
- **Deterministic Decision Engines**: Stockout day-by-day balance simulation, FEFO batch matching without double allocation, and net procurement deficit calculation.

### Layer 5: External AI Provider Integration
- Optional Groq or Gemini REST integration (`core/services/ai/provider.py`) invoked only for natural-language explanation polishing and cached in `AIExplanationRecord` by SHA-256 `context_hash`. Falls back automatically to deterministic templates when `AI_ENABLED=False` or on timeout/error.

---

## 2. Django Application Responsibilities

| App | Responsibility | Key Models |
|---|---|---|
| `core` | Dashboard aggregation, CSV seed import, AI services, Operational Assistant, cached explanations | `AIExplanationRecord` |
| `accounts` | Administrator settings stub and facility-level access control | `UserFacilityAccess` |
| `facilities` | Healthcare facility registry, coordinates, and operational status | `Facility` |
| `medicines` | Standardized medicine master catalog, dosage forms, units, essential flag | `Medicine` |
| `inventory` | Facility-medicine stock levels, batch/expiry ledger, and reconciliation | `Inventory`, `MedicineBatch` |
| `forecasting` | Historical consumption, chronological model evaluation, demand forecasts, stockout projections | `ConsumptionHistory`, `ModelEvaluation`, `ForecastResult`, `StockoutPrediction` |
| `redistribution` | Directed transport routes, FEFO transfer proposals, approval/dispatch/receipt lifecycle, audit logs | `TransportRoute`, `RedistributionProposal`, `RedistributionProposalItem`, `RedistributionAuditLog` |
| `procurement` | Supplier catalog, purchase orders, procurement recommendations, approval/PO creation, audit logs | `Supplier`, `PurchaseOrder`, `ProcurementRecommendation`, `ProcurementAuditLog` |

---

## 3. Data Flow Through the System

1. **Seed Ingestion**: `import_medrelay_data` loads the 8 CSVs in dependency order (`Facility`, `Medicine`, `Supplier`, `PurchaseOrder`, `MedicineBatch`, `Inventory`, `ConsumptionHistory`, `TransportRoute`).
2. **Consumption -> Forecasts**: `train_forecasting_models` evaluates candidate models on `ConsumptionHistory` (strictly `< reference_date`); `generate_demand_forecasts` writes 30-day `ForecastResult` rows per `(facility, medicine)`.
3. **Forecasts + Inventory + POs -> Stockouts**: `generate_stockout_predictions` simulates 30-day closing balances from `Inventory.available_stock`, `ForecastResult`, and open `PurchaseOrder` outstanding quantities, saving `StockoutPrediction`.
4. **Stockouts + Batches + Routes -> Redistribution**: `generate_redistribution_proposals` matches safe donor surpluses with recipient shortages using FEFO `MedicineBatch` allocation and active `TransportRoute`s, saving `RedistributionProposal` (`proposed` status; zero stock change until `dispatched`).
5. **Unresolved Deficits + Suppliers -> Procurement**: `generate_procurement_recommendations` subtracts usable stock, confirmed incoming POs, and `approved`/`dispatched` redistribution from 30-day target stock, ranks `Supplier`s, and saves `ProcurementRecommendation` (`proposed` status; PO created only after `approved` + live revalidation).
6. **Verified Context -> AI Explanations**: `context_builder.py` extracts exact IDs and numbers from these models to generate cached `AIExplanationRecord`s and Operational Assistant responses.
