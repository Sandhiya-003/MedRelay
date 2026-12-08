# MedRelay Technical Explanation (Interview Reference)

## 1. Framework & Database Choices
- **Why Django**: Django provides built-in ORM migrations, `transaction.atomic()`, `select_for_update()` row locking, CSRF protection, authentication/permissions, and server-rendered templates—ideal for a multi-module enterprise decision-support system without the overhead of a separate React SPA.
- **Why PostgreSQL (Target) vs. SQLite (Local Dev)**: PostgreSQL is configured via `DB_ENGINE=postgresql` in `config/settings.py` for production concurrency (`select_for_update()` row-level locking during dispatch/receipt and PO creation). SQLite (`db.sqlite3`) is supported as a local fallback when PostgreSQL/Docker Desktop is unavailable, using portable Django ORM constraints and queries.

---

## 2. Forecasting Pipeline & Chronological Validation
- **Features (`forecasting/services/forecasting_pipeline.py`)**:
  - Calendar features: `day_of_week_num`, `month`, `week_of_year`.
  - Strictly causal lags (`shift(1)`, `shift(7)`, `shift(14)`) and rolling means (`roll_mean_7`, `roll_mean_14`, `roll_mean_30` computed on `shift(1)`). Every feature for date `t` uses only data from `<= t - 1`, preventing future leakage.
- **Why Chronological Splitting Matters**: Random k-fold splitting leaks future seasonal spikes and trend levels into training. `split_chronological` reserves the most recent 30 days (`2026-11-07` to `2026-12-06`, `18,000` rows) as the holdout test set after a 30-day validation window.
- **Why Moving Average Baseline + WAPE**:
  - Comparing ML models against `MovingAverageBaseline` (`roll_mean_14`) verifies whether added complexity actually reduces error.
  - Because `8.73%` of consumption rows are `0` (and `95` pairs are intermittent), MAPE would divide by zero. We use **MAE**, **RMSE**, and **WAPE** (`sum(|y_true - y_pred|) / sum(y_true)`):
    - `RandomForestRegressor`: **MAE `13.5267`**, **RMSE `36.4542`**, **WAPE `25.92%`** (Selected Best)
    - `LinearRegression`: MAE `15.8704`, RMSE `39.6795`, WAPE `30.41%`
    - `MovingAverageBaseline`: MAE `18.8437`, RMSE `46.8704`, WAPE `36.11%`
  - **Evaluation Limits**: Recursive multi-step forecasting compounds step errors over 30 days, and WAPE was measured on a single 30-day holdout window of synthetic data (`seed=42`).

---

## 3. Deterministic Stockout Engine
- ML provides demand estimates (`ForecastResult`); ordinary inventory arithmetic determines stockouts (`forecasting/services/stockout_engine.py`):
  - `Available Stock = max(0, current_stock - reserved_stock)` (expired/quarantined batches are already excluded from `current_stock`).
  - Each day `d`: `raw_closing = opening + incoming_po_on_d - predicted_demand_d`.
  - **Same-day convention**: Incoming POs/transfers arrive at start of day before that day's demand.
  - **Non-negative physical stock**: `closing = max(0.0, raw_closing)`. Unmet demand on stockout days does not accumulate as negative debt against future deliveries (verified in `F009/M002` regression test: `209` starting stock runs out on Day 2 `2026-12-09`, and Day 6 PO of `2,210` minus Day 6 demand `33.12` = `2,177`).

---

## 4. Redistribution: Donor Surplus, FEFO, & Double-Allocation Prevention
- **Donor Surplus (`donor_analysis.py`)**:
  - `Usable = min(Available Stock, sum of active unexpired non-quarantined batches)`
  - `Transferable Surplus = max(0, Usable + confirmed_PO_before_dispatch - Projected_Donor_Demand (prep+transit+protection) - Safety_Stock - approved_outbound)`
- **Recipient Shortage (`recipient_analysis.py`)**:
  - `Target Stock = Safety_Stock + ceil(14-day Forecast Demand)`
  - `Shortage = max(0, Target Stock - Available Stock - early_confirmed_POs)`
- **FEFO Batch Allocation (`batch_allocation.py`)**: Sorts active unexpired batches by `expiry_date ASC` and rejects any batch with `< 14` days remaining shelf life at expected arrival.
- **No Double Allocation (`matching_engine.py`)**: Maintains in-memory `donor_ledger` and `batch_ledger` across all recipient iterations so a donor's surplus and batch units can never be promised to two recipients simultaneously.

---

## 5. Procurement: Supplier Ranking & Revalidation
- **Net Requirement (`requirement_engine.py`)**:
  - `Target Stock (30d) = Safety_Stock + ceil(30-day Forecast Demand)`
  - `Projected Position = Usable + Confirmed_Incoming_POs + Approved/Dispatched_Transfers_In - Approved_Transfers_Out`
  - `Required = max(0, Target - Projected)`
  - `Recommended Order = max(Required, Selected_Supplier.minimum_order_quantity)`
- **Supplier Ranking (`supplier_ranking.py`)**: Evaluates only non-`inactive` suppliers with historical supply evidence for that medicine using Lead Time (35%), Latest Unit Price (30%), Historical On-Time & Fulfillment Reliability (25%), and Status (10%).
- **Lifecycle & Transactions**: Creating or approving a `RedistributionProposal` or `ProcurementRecommendation` **never** alters stock or creates a PO. Stock only changes inside `transaction.atomic()` + `select_for_update()` at **Dispatch** (deduct source) and **Receipt** (credit destination). `convert_to_purchase_order` revalidates live stock first and logs a `REVALIDATION_WARNING` if the shortage was already resolved.

---

## 6. AI Grounding, Permissions & Reconciliation
- **Why LLMs Explain Instead of Calculate**: LLMs cannot guarantee arithmetic precision or row-level authorization. `context_builder.py` supplies verified DB numbers; `provider.py` requests structured JSON and falls back deterministically if `AI_ENABLED=False` or on timeout/error.
- **Facility Access Control (`accounts/services.py`)**: `UserFacilityAccess` fails closed for non-superusers across list views, detail URLs (blocking URL manipulation with `403`), and the `/assistant/` query router.
- **Reconciliation (`inventory/services/reconciliation.py`)**: Non-mutating check verifying `Inventory.current_stock`, `quarantined_stock`, and `expired_stock_pending_disposal` match `MedicineBatch` totals (`600` pairs, `0` mismatches).
