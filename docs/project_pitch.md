# MedRelay Project Pitch & Evaluator Q&A

## 30-Second Introduction
**MedRelay** ("The right medicine. The right place. The right time.") is a Django-based medicine supply-chain intelligence and decision-support platform. Using demand forecasting, deterministic stockout projection, FEFO batch redistribution matching, and supplier-ranked procurement planning, MedRelay helps healthcare networks prevent stockouts and reduce expiry wastage—while keeping humans in control of every inventory movement and purchase order.

---

## 1-Minute Explanation
Healthcare facilities often face critical medicine stockouts at one hospital while nearby clinics hold excess stock nearing expiry. MedRelay solves this across four integrated layers on top of a modular Django architecture:
1. **Forecasting & Stockout Simulation**: Scikit-learn models trained chronologically on `258,000` daily consumption rows feed a deterministic 30-day balance engine that accounts for reserved stock, safety stock, and open purchase orders.
2. **FEFO Redistribution**: Matches safe donor surpluses to projected shortages using exact medicine compatibility, active transport routes, and minimum shelf-life rules without double-allocating donor stock.
3. **Procurement Planning**: For deficits redistribution cannot resolve, MedRelay ranks suppliers with historical supply evidence by lead time, price, and reliability, and gates PO creation behind live revalidation.
4. **Grounded AI Explanations**: A read-only Operational Assistant and cached explanation layer translate verified database records into clear operational summaries, with deterministic fallback when an LLM is disabled.

---

## 3-Minute Technical Explanation
MedRelay is built on **Python 3.12** and **Django 6.1.4** across eight domain apps (`core`, `accounts`, `facilities`, `medicines`, `inventory`, `forecasting`, `redistribution`, `procurement`), configured for **PostgreSQL** (`psycopg2-binary`) with a local SQLite fallback.

1. **Leak-Free ML Forecasting**: `forecasting/services/forecasting_pipeline.py` builds strictly causal lag (`1, 7, 14`) and rolling (`7, 14, 30`) features using `shift(1)` and evaluates `MovingAverageBaseline`, `LinearRegression`, and `RandomForestRegressor` on a chronological 30-day holdout (`18,000` test rows). `RandomForestRegressor` achieved `25.92%` WAPE vs. `36.11%` for the baseline.
2. **Deterministic Stockout & Inventory Integrity**: `stockout_engine.py` simulates day-by-day balances (`available = current - reserved`, excluding expired and quarantined batches). `Inventory` and `MedicineBatch` reconcile across all `600` pairs (`0` mismatches).
3. **Safe Redistribution & Procurement**: `matching_engine.py` uses an in-memory donor and batch ledger so surplus is never double-allocated. State-changing operations (`dispatch_proposal`, `receive_proposal`, `convert_to_purchase_order`) run inside `transaction.atomic()` with `select_for_update()` row locking, permission checks, and `UserFacilityAccess` facility isolation.
4. **Grounded AI & Guardrails**: `core/services/ai/` never lets an LLM compute stock quantities or execute SQL/mutations. Contexts are hashed (`SHA-256`) and cached in `AIExplanationRecord`, with full deterministic fallback and `28` passing automated tests.

---

## Five Key Differentiators
1. **Deterministic Arithmetic + ML Separation**: ML predicts demand only; stockouts, transfer quantities, and procurement deficits use auditable deterministic formulas.
2. **Batch-Level FEFO & Anti-Double-Allocation**: Allocates specific `MedicineBatch` records by earliest expiry while enforcing remaining shelf life at arrival and preventing overlapping donor commitments.
3. **Human-in-the-Loop Lifecycle**: Proposals and recommendations never mutate stock; dispatch, receipt, and PO creation require explicit permission-protected approvals and live revalidation.
4. **Grounded, Fail-Safe AI**: Strict JSON context grounding, `UserFacilityAccess` fail-closed scoping, prompt-injection guardrails, and deterministic fallback when `AI_ENABLED=False`.
5. **Reproducible End-to-End Pipeline**: Idempotent CSV import (`262,600+` rows) and modular CLI commands with a configurable `MEDRELAY_REFERENCE_DATE`.

---

## Five Likely Evaluator Questions & Answers

**Q1: Why didn't you let the LLM query the database directly or calculate stockout dates?**
> LLMs are non-deterministic and prone to arithmetic errors and SQL injection/authorization bypasses. In MedRelay, Django ORM services compute and authorize all numbers first; the LLM only formats verified JSON context into readable explanations, with a deterministic fallback if unavailable.

**Q2: How do you prevent data leakage in your demand forecasting pipeline?**
> We sort chronologically per `(facility, medicine)`, apply `shift(1)` before computing any lag or rolling mean so date `t` never sees `t` or `t+1`, and split chronologically into train, validation, and a 30-day holdout test period—never random k-fold.

**Q3: What happens if two shortage facilities need the same donor's surplus?**
> `matching_engine.py` prioritizes recipients by severity and stockout urgency and maintains an in-memory `donor_ledger` and `batch_ledger`. Each allocation decrements those ledgers immediately, guaranteeing total proposed transfers never exceed safe donor surplus.

**Q4: Why didn't `Inventory` change when a redistribution proposal or procurement recommendation was approved?**
> Approval only records authorization. Physical stock changes only at **Dispatch** (deducting source batches and inventory inside `transaction.atomic()` + `select_for_update()`) and **Receipt** (creating destination batches and crediting destination inventory). Similarly, procurement creates a `Pending` PO only after live stock revalidation confirms the shortage still exists.

**Q5: What are the honest limitations of the current system?**
> The dataset is synthetic (`as_of = 2026-12-07`), and because local PostgreSQL/Docker Desktop and a live Groq/Gemini API key were unavailable in this environment, tests and benchmarks ran on SQLite with mocked external AI calls.

---

## Novelty & Limitations Summary
MedRelay's contribution is **integrated, safety-first engineering**: unifying forecasting, FEFO redistribution, procurement, and grounded AI in one auditable healthcare supply-chain workflow. It is a decision-support prototype on synthetic data—not a clinically validated or production-deployed hospital ERP.
