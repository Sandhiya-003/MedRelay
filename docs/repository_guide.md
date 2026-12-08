# MedRelay Repository Guide

This guide helps new developers navigate the MedRelay codebase.

## Top-Level Structure

```text
MedRelay/
├── config/                 # Django project settings, URLs, WSGI/ASGI
├── core/                   # Dashboard, Operational Assistant, CSV importer, AI services
├── accounts/               # Facility-level access control (UserFacilityAccess, PrivateDeploymentMiddleware)
├── facilities/             # Healthcare facility registry (F001-F015)
├── medicines/              # Medicine Master catalog (M001-M040) & Add Medicine workflow
├── inventory/              # Inventory balances, FEFO batch/expiry monitor, reconciliation
├── forecasting/            # Consumption history (258k rows), ML pipeline, stockout engine
├── redistribution/         # Transport routes, FEFO matching, approval/dispatch/receipt lifecycle
├── procurement/            # Suppliers, PurchaseOrders, requirement engine, supplier ranking, PO workflow
├── data/seed/              # Synthetic CSV datasets (8 files), generator script, validation report
├── templates/              # Shared base layout, partials, and per-app Django templates
├── static/                 # Custom CSS design tokens and vanilla JS / Chart.js initializers
├── docs/                   # Architecture, diagrams, technical explanation, demo script, release docs
├── manage.py               # Django CLI entrypoint
├── requirements.txt        # Pinned Python dependencies
├── Procfile                # Production Gunicorn WSGI startup command
├── .env.example            # Environment variable template (placeholders only)
├── CHANGELOG.md            # Phase 1-8 milestone history
├── DEPLOYMENT.md           # Production & PostgreSQL setup and 12-step demo workflow
└── README.md               # Project overview and quickstart
```

## Where Key Functionality Lives

| Capability | Primary Location |
|---|---|
| Settings, Security, DB & AI Config | `config/settings.py` |
| URL Routing | `config/urls.py` and `<app>/urls.py` |
| Private Deployment & Facility Access | `accounts/middleware.py`, `accounts/services.py` |
| Synthetic CSV Import | `core/management/commands/import_medrelay_data.py` |
| Inventory & Batch Reconciliation | `inventory/services/reconciliation.py` |
| ML Forecasting & Stockout Engine | `forecasting/services/data_analysis.py`, `forecasting_pipeline.py`, `stockout_engine.py` |
| Redistribution Matching & Lifecycle | `redistribution/services/donor_analysis.py`, `recipient_analysis.py`, `batch_allocation.py`, `matching_engine.py`, `redistribution_engine.py` |
| Procurement & Supplier Ranking | `procurement/services/supplier_ranking.py`, `requirement_engine.py`, `procurement_workflow.py` |
| AI Decision Explainer & Assistant | `core/services/ai/provider.py`, `context_builder.py`, `decision_explainer.py`, `operational_assistant.py` |
| Automated Test Suites | `core/tests.py`, `core/tests_ai.py`, `core/tests_e2e.py`, `core/tests_release.py`, `forecasting/tests.py`, `redistribution/tests.py`, `procurement/tests.py` |
