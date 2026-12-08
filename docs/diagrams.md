# MedRelay Architecture & Workflow Diagrams

## A. System Architecture

```mermaid
flowchart TB
  subgraph Presentation["Presentation Layer"]
    TPL["Django Templates + Tailwind CSS + HTMX + Chart.js"]
  end

  subgraph Web["Application & Access Layer"]
    VIEWS["Thin Django Views (core, medicines, inventory, forecasting, redistribution, procurement)"]
    AUTH["Auth, Permissions & UserFacilityAccess (accounts/services.py)"]
  end

  subgraph Services["Intelligence & Decision Services"]
    FCST["Forecasting Pipeline (Scikit-learn, Pandas)"]
    STOCK["Deterministic Stockout Engine"]
    RED["Redistribution Matching & FEFO Engine"]
    PROC["Procurement Requirement & Supplier Ranking"]
    REC["Inventory Reconciliation Service"]
    AI["AI Decision Explainer & Query Router (core/services/ai/)"]
  end

  subgraph Data["Data & ORM Layer"]
    ORM["Django ORM (select_for_update, transaction.atomic, constraints)"]
    DB[("PostgreSQL (Target) / SQLite (Local Dev)")]
  end

  subgraph External["Optional External AI"]
    LLM["Groq / Gemini REST API (when AI_ENABLED=True)"]
  end

  TPL --> VIEWS
  VIEWS --> AUTH
  AUTH --> Services
  FCST --> ORM
  STOCK --> ORM
  RED --> ORM
  PROC --> ORM
  REC --> ORM
  AI --> ORM
  ORM --> DB
  AI -. "Optional JSON polish / Fallback if disabled" .-> LLM
```

---

## B. Medicine Supply Decision Workflow

```mermaid
flowchart LR
  A["Inventory, Batches & ConsumptionHistory"] --> B["Demand Forecast (30-Day ForecastResult)"]
  B --> C["Deterministic Stockout Prediction (StockoutPrediction)"]
  C --> D["Redistribution Evaluation (Donor Surplus vs Shortage)"]
  D --> E["Procurement Evaluation (Unresolved Deficit + Supplier Ranking)"]
  E --> F{"Human Administrator Approval"}
  F -- "Redistribution Approved" --> G["Dispatch (Deduct Source) -> Receipt (Credit Dest)"]
  F -- "Procurement Approved" --> H["Revalidate Stock -> Create PurchaseOrder (Pending)"]
  H --> I["Supplier Delivery & Batch Receipt"]
```

---

## C. Redistribution Workflow

```mermaid
flowchart TD
  S1["Identify Donors: Usable - Demand - Safety > 0"] --> S3["Match Exact Medicine ID"]
  S2["Identify Recipients: Critical / High / Medium Shortages"] --> S3
  S3 --> S4["FEFO Batch Allocation (Active, Unexpired, >=14d Shelf Life)"]
  S4 --> S5["Validate TransportRoute (Non-Suspended, Lead Time)"]
  S5 --> S6["Deduct from In-Memory Ledger (Prevent Double Allocation)"]
  S6 --> S7["Save RedistributionProposal (Status: Proposed, No Stock Change)"]
  S7 --> S8{"Authorized Admin Review"}
  S8 -- "Reject / Cancel" --> S9["Rejected / Cancelled (Inventory Unchanged)"]
  S8 -- "Approve" --> S10["Approved (Inventory Unchanged)"]
  S10 --> S11["Dispatch (Atomic select_for_update: Deduct Source Batch & Inventory)"]
  S11 --> S12["Receive (Atomic: Create Dest Batch & Credit Dest Inventory)"]
```

---

## D. Procurement Workflow

```mermaid
flowchart TD
  P1["Calculate Target Stock = Safety + 30d Forecast Demand"] --> P2["Projected Position = Usable + Open POs + Approved/Dispatched Transfers - Approved Outgoing"]
  P2 --> P3["Deficit = max(0, Target - Projected)"]
  P3 --> P4{"Deficit > 0?"}
  P4 -- "No" --> P5["Sufficient (No Procurement Needed)"]
  P4 -- "Yes" --> P6["Rank Eligible Suppliers (Evidence, Lead Time, Price, Reliability, Status)"]
  P6 --> P7["Apply Supplier MOQ & Estimate Cost"]
  P7 --> P8["Save ProcurementRecommendation (Status: Proposed, No PO Created)"]
  P8 --> P9{"Authorized Admin Review"}
  P9 -- "Reject" --> P10["Rejected"]
  P9 -- "Approve" --> P11["Approved"]
  P11 --> P12["Convert to PO: Revalidate Live Stock Position"]
  P12 -- "Shortage Resolved" --> P13["Block PO & Log Revalidation Warning"]
  P12 -- "Shortage Still Open" --> P14["Create PurchaseOrder (Pending) Linked via source_recommendation"]
```
