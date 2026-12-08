# MedRelay - Dataset Documentation

All data is **synthetic**. Facility names, people, suppliers, quantities and costs are fictional and do not describe real hospitals or patients. No patient-level data exists in any file.

Snapshot date (`as_of`) = **2026-12-07**; random seed = **42**; consumption history = **430 days** ending the day before the snapshot.

## Files and record counts

| file | rows |
|---|---|
| facilities.csv | 15 |
| medicines.csv | 40 |
| suppliers.csv | 10 |
| inventory.csv | 600 |
| medicine_batches.csv | 1672 |
| consumption_history.csv | 258000 |
| purchase_orders.csv | 2053 |
| transport_routes.csv | 210 |

## facilities.csv

Fictional healthcare facilities across Tamil Nadu (real cities/pincodes, fictional names and people).

- **Primary key:** `facility_id`
- **Foreign keys:** none

| column | type | definition |
|---|---|---|
| facility_id | string | Primary key (F001...) |
| facility_name | string | Fictional facility name |
| facility_type | string | Government Hospital, Private Hospital, Primary Health Centre, Medical College Hospital, Community Health Centre |
| city | string | City/town |
| district | string | Tamil Nadu district |
| state | string | Always Tamil Nadu |
| pincode | string | 6-digit postal code (string to keep format) |
| latitude | float | Decimal degrees |
| longitude | float | Decimal degrees |
| contact_person | string | Fictional contact name |
| operational_status | string | operational or limited_operations |

## medicines.csv

Catalogue of 40 commonly used medicines. Identity (name, strength, form, unit) is fixed here and referenced by ID everywhere else.

- **Primary key:** `medicine_id`
- **Foreign keys:** none

| column | type | definition |
|---|---|---|
| medicine_id | string | Primary key (M001...) |
| medicine_name | string | Generic name with strength and dosage form |
| generic_name | string | Active ingredient(s) |
| brand_name | string | Optional fictional brand; blank when generic |
| category | string | Antibiotics, Analgesics, Antidiabetics, Antihypertensives, Cardiovascular, Gastrointestinal, Emergency, Respiratory, Vitamins & Supplements |
| dosage_form | string | tablet, capsule, syrup, injection, infusion, inhaler, sachet |
| strength | string | Per-unit strength |
| unit_of_measure | string | Unit used for ALL quantities of this medicine (tablet, capsule, bottle, vial, ampoule, inhaler, sachet) |
| storage_requirement | string | Storage condition; cold-chain items say 2-8°C |
| essential_medicine_flag | string | Y/N - treated as an essential medicine in this dataset (illustrative, not an official list) |

## suppliers.csv

Fictional suppliers with lead time and minimum order quantity.

- **Primary key:** `supplier_id`
- **Foreign keys:** none

| column | type | definition |
|---|---|---|
| supplier_id | string | Primary key (S001...) |
| supplier_name | string | Fictional name |
| city | string | City |
| state | string | State |
| average_lead_time_days | integer | Typical order-to-delivery days |
| minimum_order_quantity | integer | Minimum units per order line |
| supplier_status | string | active, probation, inactive (inactive supplier appears only on older orders) |

## inventory.csv

Current stock snapshot at `as_of` for every facility-medicine pair (full 15 x 40 grid).

- **Primary key:** `inventory_id`
- **Foreign keys:** facility_id -> facilities; medicine_id -> medicines

| column | type | definition |
|---|---|---|
| inventory_id | string | Primary key (INV0001...) |
| facility_id | string | FK |
| medicine_id | string | FK |
| current_stock | integer | Usable stock = sum of remaining quantity in ACTIVE batches (excludes expired and quarantined) |
| reserved_stock | integer | Part of current_stock allocated to pending issues/transfers (<= current_stock) |
| minimum_stock_level | integer | Minimum desirable stock (safety days + 3 days of demand) |
| safety_stock | integer | Buffer never to be given away (3/5/7 days of demand for non-essential/essential/emergency) |
| reorder_level | integer | Stock level at which to reorder (demand x (safety days + average supplier lead time)) |
| last_updated | date | ISO date of last stock update (0-2 days before as_of) |
| quarantined_stock | integer | Extra column: units in quarantined batches (held, not usable, not in current_stock) |
| expired_stock_pending_disposal | integer | Extra column: units in expired batches (not usable, not in current_stock) |

## medicine_batches.csv

Batch-level stock with expiry. Contains active, expired, quarantined and depleted batches; every batch links to the purchase order that delivered it.

- **Primary key:** `batch_id`
- **Foreign keys:** facility_id -> facilities; medicine_id -> medicines; supplier_id -> suppliers; purchase_order_id -> purchase_orders

| column | type | definition |
|---|---|---|
| batch_id | string | Primary key (B00001...) |
| facility_id | string | FK |
| medicine_id | string | FK |
| batch_number | string | Manufacturer-style batch label, unique |
| quantity_received | integer | Units delivered (equals the PO received_quantity) |
| quantity_remaining | integer | Units still held in this batch |
| manufacturing_date | date | Before received_date and expiry_date |
| expiry_date | date | Batch expiry |
| received_date | date | Equals the PO actual_delivery_date |
| supplier_id | string | FK |
| unit_cost | float | INR per unit; equals PO unit_price |
| batch_status | string | active = usable; expired = past expiry, awaiting disposal; quarantined = on hold; depleted = fully consumed (kept for history) |
| quarantine_reason | string | Only for quarantined batches |
| purchase_order_id | string | FK to the delivering order |

## consumption_history.csv

Daily consumption per facility-medicine pair, one row per day, ending the day before as_of. No predictions, no future rows.

- **Primary key:** `consumption_id`
- **Foreign keys:** facility_id -> facilities; medicine_id -> medicines

| column | type | definition |
|---|---|---|
| consumption_id | string | Primary key (C0000001...) |
| facility_id | string | FK |
| medicine_id | string | FK |
| consumption_date | date | ISO date |
| quantity_consumed | integer | Units dispensed/issued that day (>= 0, zero days occur) |
| day_of_week | string | Monday..Sunday |
| demand_category | string | Generating pattern of the pair: stable, increasing_trend, declining_trend, weekly_variation, occasional_spikes, seasonal, irregular |

## purchase_orders.csv

Historical and open procurement. Orders that delivered the live batches are included, plus older orders and open pending/delayed orders.

- **Primary key:** `purchase_order_id`
- **Foreign keys:** facility_id -> facilities; supplier_id -> suppliers; medicine_id -> medicines

| column | type | definition |
|---|---|---|
| purchase_order_id | string | Primary key (PO00001...) |
| facility_id | string | FK |
| supplier_id | string | FK |
| medicine_id | string | FK |
| order_date | date | Order placed |
| ordered_quantity | integer | Units ordered |
| received_quantity | integer | Units received (0 for open/cancelled) |
| expected_delivery_date | date | Promised delivery |
| actual_delivery_date | date | Blank until delivered / when cancelled |
| order_status | string | completed (full, <=2 days late); delayed (full but >2 days late, OR open and past expected date); partially_fulfilled (delivered short); pending (open, not yet due); cancelled |
| unit_price | float | INR per unit |
| delay_days | integer | actual - expected (for open delayed orders: as_of - expected; 0 for pending/cancelled) |

## transport_routes.csv

Directed transport links between every pair of facilities (N x (N-1)).

- **Primary key:** `route_id`
- **Foreign keys:** source_facility_id, destination_facility_id -> facilities

| column | type | definition |
|---|---|---|
| route_id | string | Primary key (R001...) |
| source_facility_id | string | FK |
| destination_facility_id | string | FK |
| distance_km | float | Great-circle distance x road factor (1.30-1.45 under 150 km, 1.18-1.32 beyond) |
| estimated_transport_hours | float | Distance / average speed + 0.75 h handling |
| transport_cost | float | INR: 450 base + per-km rate by mode |
| transport_mode | string | road_van, road_truck, refrigerated_van, refrigerated_truck (refrigerated when source is a medical college hospital hub) |
| route_status | string | active, limited, suspended |

## Relationships

- `inventory` is 1 row per (facility, medicine); its stock is the sum of that pair's active `medicine_batches`.
- `medicine_batches` -> `purchase_orders` (many batches never share an order; each batch has exactly one delivering order).
- `consumption_history` has one row per (facility, medicine, day).
- `transport_routes` connects facilities; `purchase_orders` connects facilities, suppliers and medicines.

## Generation assumptions

1. **Demand model:** daily units = base demand x facility size x per-pair noise x trend x weekday profile x seasonality x holiday dip x spike multiplier, drawn from an over-dispersed (gamma-Poisson) distribution, so zero days appear naturally for low-volume pairs.
2. **Patterns by medicine:** stable, increasing, declining, weekly, spike-prone, seasonal and irregular (intermittent) patterns are assigned per medicine and recorded per row in `demand_category`. Seasonality follows the north-east monsoon (respiratory/antibiotic/fever) and summer (ORS). Outbreak spikes are shared across facilities for the same medicine (with offsets).
3. **Consumption is uncensored demand:** stock-outs do not suppress consumption history.
4. **Stock levels are posture-driven, not random:** each facility has a posture (critical, moderate, sufficient, surplus) that sets the days-of-cover distribution of its pairs; thresholds (safety, minimum, reorder) derive from last-28-day demand, essential status and supplier lead time.
5. **Batches reconcile with inventory:** `current_stock` = sum of active batch remainders. Expired and quarantined units are held in separate batches and in separate inventory columns, never in `current_stock`.
6. **FEFO consumption logic:** for normal pairs the earliest-expiry batch is sized so it can be consumed before expiry; for surplus-prone pairs some earliest batches are deliberately oversized (expiry risk).
7. **Batch <-> PO linkage:** each batch is delivered by one PO (same facility, medicine, supplier, quantity, price, delivery date). Older fully consumed batches are not retained, so older orders in `purchase_orders` have no batch rows.
8. **Supplier eligibility** depends on medicine category; cold-chain insulin comes only from the cold-chain suppliers; the inactive supplier appears only on orders older than 210 days.
9. **Transport:** distances are great-circle distance times a road factor; routes exist for every directed facility pair; a few are limited/suspended.
10. **Currency:** INR. **Dates:** ISO `YYYY-MM-DD`. **Quantities:** integers in each medicine's `unit_of_measure`.
11. **Forecasting hygiene:** consumption ends at as_of - 1; there is no prediction file and no feature uses data after a row's date. Hold out the final weeks for validation and use time-ordered splits.

## Scenario anchor records

The five scenarios are supported by real rows (computed proof in `data_validation_report.md`, section 9):

- **A - shortage:** facility `F009` (Hospital A), medicine `M002`: rising demand, about 3 days of cover, replenishment order due after projected stock-out.
- **B - surplus:** facility `F004` (Hospital B), same medicine: about 120 days of cover and a large batch expiring in about 52 days.
- **C - redistribution:** route `F004` -> `F009` in `transport_routes` (active); B keeps its safety stock after transferring.
- **D - procurement:** facility `F010`, medicine `M005`: stock below safety, every other facility is at or below its own safety buffer, existing order is delayed.
- **E - expiry prevention:** facility `F008`, medicine `M024`: batch expiring in about 27 days holds far more than normal use can consume.

Many other pairs also exhibit these situations naturally. Scenario anchors require facilities F004/F008/F009/F010 and medicines M002/M005/M024; if you reduce `--n-facilities` or `--n-medicines` below those, the scenario sections are skipped.

## Configurable parameters

`--seed`, `--as-of`, `--history-days`, `--n-facilities` (<=15), `--n-medicines` (<=40), `--n-suppliers` (<=10), `--n-historical-po`, `--open-po-rate`, `--output-dir`. Inventory = facilities x medicines; batch and order counts follow from the stock logic.