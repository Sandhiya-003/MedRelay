# Changelog

All notable milestones in the MedRelay project are documented below.

## [v1.0-rc1] – Local/Demo Release Candidate

### Phase 8 – Release Candidate Hardening & Deployment Readiness
- Added `MEDRELAY_PRIVATE_DEPLOYMENT` toggle and `PrivateDeploymentMiddleware` (`accounts/middleware.py`) to require authentication across all operational pages in private deployments while preserving local demo mode when disabled.
- Added `/health/` JSON health-check endpoint (`core/views.py`) verifying database connectivity without exposing credentials.
- Hardened `config/settings.py` with `ImproperlyConfigured` secret-key enforcement for `DEBUG=False`, `CSRF_TRUSTED_ORIGINS`, `SESSION_COOKIE_HTTPONLY`, `X_FRAME_OPTIONS`, `SECURE_HSTS_SECONDS`, and structured `LOGGING`.
- Added `docs/release_candidate.md` and `core/tests_release.py` (`30/30` tests passing).

### Phase 7 – Portfolio Documentation & Technical Presentation
- Created `README.md`, `docs/architecture.md`, `docs/diagrams.md`, `docs/technical_explanation.md`, `docs/demo_script.md`, `docs/project_pitch.md`, `docs/limitations_and_roadmap.md`, and `docs/screenshot_guide.md`.

### Phase 6 – End-to-End Validation, Reliability & Deployment Prep
- Enforced fail-closed `UserFacilityAccess` checks across facility-scoped list, detail, and action views.
- Added non-mutating `reconcile_inventory_and_batches` service (`inventory/services/reconciliation.py`).
- Added `test_ai_provider` management command (`core/management/commands/test_ai_provider.py`).
- Configured `WhiteNoise` static serving, `gunicorn` `Procfile`, and `DEPLOYMENT.md`.
- Added end-to-end integration tests (`core/tests_e2e.py`) covering Scenarios A–D.

### Phase 5 – AI Decision Intelligence & Final Integration
- Added `core/services/ai/` (`provider.py`, `prompt_templates.py`, `context_builder.py`, `recommendation_analyser.py`, `decision_explainer.py`, `operational_assistant.py`) supporting Groq and Gemini with deterministic fallback.
- Added `AIExplanationRecord` (`core/models.py`) for SHA-256 context-hashed caching and source traceability, plus `UserFacilityAccess` (`accounts/models.py`).
- Integrated cached explanations into Stockout, Redistribution, and Procurement detail pages, unified Supply Overview dashboard (`/`), and read-only Operational Assistant (`/assistant/`).

### Phase 4 – Intelligent Procurement Planning
- Added `ProcurementRecommendation`, `ProcurementAuditLog`, and `PurchaseOrder.source_recommendation` traceability (`procurement/models.py`).
- Built `supplier_ranking.py`, `requirement_engine.py`, `procurement_workflow.py`, `analyse_procurement_requirements`, and `generate_procurement_recommendations`.
- Built Procurement dashboard, detail view, planning reports, CSV export, and pre-PO live revalidation workflow.

### Phase 3 – Smart Resource Redistribution
- Audited and documented the Phase 2 `F009/M002` stockout-clamping behavior with regression tests.
- Added `RedistributionProposal`, `RedistributionProposalItem`, and `RedistributionAuditLog` (`redistribution/models.py`).
- Built `donor_analysis.py`, `recipient_analysis.py`, `batch_allocation.py` (FEFO), `matching_engine.py` (anti-double-allocation ledger), `redistribution_engine.py` (`Proposed -> Approved -> Dispatched -> Received` with `select_for_update()`), and management commands.

### Phase 2 – Predictive Stockout Intelligence
- Added `ModelEvaluation`, `ForecastResult`, and `StockoutPrediction` (`forecasting/models.py`).
- Built `data_analysis.py`, `forecasting_pipeline.py` (chronological splits, `MovingAverageBaseline`, `LinearRegression`, `RandomForestRegressor`), `stockout_engine.py`, and 4 management commands.
- Built Stock Predictions dashboard, Stockout Detail page, and Medicine Detail demand forecast Chart.js visualizations.

### Phase 1 – Foundation, Dataset Integration & Inventory Management
- Created 8 modular Django apps, PostgreSQL/SQLite env configuration, and enterprise healthcare UI shell.
- Implemented all 8 core data models and idempotent `import_medrelay_data` management command (`262,600+` synthetic rows).
- Built Medicine Master, Inventory Management, Batch & Expiry Monitor, and live Supply Overview dashboard.
