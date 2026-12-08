# MedRelay Portfolio Screenshot Guide

Use the following 8 views when capturing portfolio screenshots from `http://127.0.0.1:8000/` (with the `2026-12-07` dataset loaded):

1. **Supply Overview Dashboard** (`/`)
   - *Filename*: `01_supply_overview.png`
   - *Visible Elements*: 4 KPI summary cards, operations KPI strip, Decision Intelligence Daily Supply Summary card, 30-day Chart.js consumption trend, and priority shortage/redistribution/procurement/expiry panels.
   - *What It Proves*: Unified multi-module visibility and enterprise healthcare UI design.

2. **Medicine Master Catalog** (`/medicines/`)
   - *Filename*: `02_medicine_master.png`
   - *Visible Elements*: Search bar, category/dosage/essential filters, paginated formulary table (`M001`–`M040`).
   - *What It Proves*: Standardized medicine master data management.

3. **Inventory & Batch Expiry Monitor** (`/inventory/expiry-monitor/?expiry_window=30d`)
   - *Filename*: `03_expiry_monitor.png`
   - *Visible Elements*: Usable active stock vs. quarantined/expired exclusion cards, reference date `2026-12-07`, and FEFO-ordered near-expiry batch table.
   - *What It Proves*: Batch-level expiry governance and strict exclusion of unusable stock.

4. **Stock Predictions & Model Evaluation** (`/predictions/`)
   - *Filename*: `04_stock_predictions.png`
   - *Visible Elements*: Critical/High risk counts, chronological Model Evaluation comparison table (`RandomForestRegressor` WAPE `25.92%` vs. `MovingAverageBaseline` `36.11%`), and filtered stockout alerts table.
   - *What It Proves*: Rigorous chronological ML evaluation and risk prioritization.

5. **Stockout Detail (`F009` / `M002`)** (`/predictions/F009/M002/`)
   - *Filename*: `05_stockout_detail_f009_m002.png`
   - *Visible Elements*: Decision Intelligence explanation card, `209` available vs. `334` safety stock, Chart.js 30-day closing stock trajectory, incoming PO `PO02040` (`2026-12-13`), and day-by-day projection ledger.
   - *What It Proves*: Transparent deterministic stockout math and explainability.

6. **Redistribution Proposal Detail (`RED00029`)** (`/redistribution/RED00029/`)
   - *Filename*: `06_redistribution_detail_red00029.png`
   - *Visible Elements*: Donor (`F008`) vs. Recipient (`F009`) positions, `3,442` proposed units, FEFO batch `M011-2401-00871` (`37` days shelf life at arrival), transport route `R106`, and audit history.
   - *What It Proves*: Safe donor surplus calculation, FEFO allocation, and human approval workflow.

7. **Procurement Recommendation Detail (`PRC00228`)** (`/procurement/PRC00228/`)
   - *Filename*: `07_procurement_detail_prc00228.png`
   - *Visible Elements*: `F010 / M005` requirement breakdown (`199` units), supplier comparison ranking `S002` (`score 96.86`, `INR 5,828.71`) over `S001` and `S007`, and PO conversion workflow.
   - *What It Proves*: Evidence-based supplier ranking and net deficit procurement planning.

8. **Operational Assistant** (`/assistant/`, logged in)
   - *Filename*: `08_operational_assistant.png`
   - *Visible Elements*: Natural-language query input, quick-query pills, and grounded response with exact IDs, data timestamp `2026-12-07`, and `source_references`.
   - *What It Proves*: Read-only, facility-scoped, grounded AI decision support.
