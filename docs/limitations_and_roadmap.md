# MedRelay Limitations & Future Roadmap

## 1. Implemented and Tested (Verified)
The following capabilities are implemented in the repository and verified by `28` passing automated tests (`core`, `forecasting`, `redistribution`, `procurement`), live management command runs, and HTTP `200` route checks on local SQLite (`db.sqlite3`):
- Idempotent 8-CSV seed import (`262,600+` rows) via `import_medrelay_data` with `--dry-run`.
- Medicine Master (`/medicines/`), Inventory Management (`/inventory/`), and FEFO Batch & Expiry Monitor (`/inventory/expiry-monitor/`).
- Non-mutating inventory-to-batch reconciliation (`reconcile_inventory_and_batches`: `600` pairs, `0` mismatches).
- Chronological ML forecasting (`MovingAverageBaseline`, `LinearRegression`, `RandomForestRegressor`) with leak-free lag/rolling features and 30-day holdout evaluation.
- Deterministic 30-day stockout simulation, risk classification, and incoming PO tracking.
- Redistribution matching with FEFO batch allocation, shelf-life validation, route filtering, double-allocation prevention, and atomic `Proposed -> Approved -> Dispatched -> Received` lifecycle with `select_for_update()` and audit logs.
- Procurement requirement calculation, evidence-based supplier ranking, MOQ handling, live pre-PO revalidation, CSV export, and audit logs.
- Cached `AIExplanationRecord` explanations, deterministic fallbacks, prompt-injection guardrails, and `UserFacilityAccess` fail-closed isolation.

---

## 2. Implemented but Externally Unverified
- **Live PostgreSQL Execution**: `config/settings.py` and `.env.example` are configured for PostgreSQL (`psycopg2-binary`), and all constraints/indexes/transactions are portable, but PostgreSQL / Docker Desktop was not running in this environment.
- **Live Groq / Gemini API Connectivity**: `core/services/ai/provider.py` and `test_ai_provider` are implemented, but no live `AI_API_KEY` was configured; external LLM calls were verified via `unittest.mock.patch` and deterministic fallback only.
- **Optional XGBoost Candidate**: Supported if `xgboost` is installed, but not installed or benchmarked in the current environment.

---

## 3. Future Improvements

1. **Live PostgreSQL Concurrency Testing**:
   - *Why it matters*: SQLite serializes writes at the database file level, whereas PostgreSQL uses row-level `select_for_update()` locks. Load testing concurrent dispatches and PO conversions on PostgreSQL is essential before multi-user deployment.
2. **Real-World Data Validation with Healthcare Partners**:
   - *Why it matters*: Synthetic data (`seed=42`) follows clean distributions. Real hospital ERP/LMIS feeds contain noisy stock adjustments, partial returns, and irregular reporting delays.
3. **Rolling-Origin Cross-Validation for Multi-Step Forecasts**:
   - *Why it matters*: Evaluating models across multiple chronological cutoffs (not just one 30-day holdout) reduces sensitivity to a single month's seasonality.
4. **Forecast Uncertainty Intervals (Quantile / Conformal Bounds)**:
   - *Why it matters*: Point forecasts alone understate risk for spike-prone medicines; prediction intervals allow risk-adjusted safety buffers.
5. **Cold-Chain & Storage-Condition Constraints**:
   - *Why it matters*: `2-8°C` items (e.g., insulin) should automatically require `refrigerated_van` or `refrigerated_truck` routes and reject ambient transport modes.
6. **Regulatory & Clinical Governance**:
   - *Why it matters*: Real inter-facility medicine transfers require pharmacist sign-off, batch recall tracking, and compliance with regional drug-control regulations.
7. **Strict Authentication for All Private Production Views**:
   - *Why it matters*: List and overview pages currently allow unauthenticated browsing for local demo convenience while scoping authenticated non-superusers via `UserFacilityAccess`. Production deployments should apply `@login_required` globally.
8. **Optimization-Based Redistribution (Google OR-Tools)**:
   - *Why it matters*: Greedy priority matching works well for sequential decisions, whereas a min-cost flow / MIP solver can globally minimize total transport cost and expiry waste across simultaneous shortages.
9. **Operational Monitoring & Scheduled Reconciliation Alerts**:
   - *Why it matters*: Automated cron/worker checks for `reconcile_inventory_and_batches` and `test_ai_provider` ensure early detection of ledger drift or external API outages.
