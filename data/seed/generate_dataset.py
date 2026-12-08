#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MedRelay - synthetic healthcare supply-chain dataset generator.

All records are SYNTHETIC. Facility names, people, suppliers and quantities are fictional.
Real Tamil Nadu cities/pincodes/coordinates are used only for geographic plausibility.

Usage:
    python generate_dataset.py                       # defaults, writes to ./medrelay_dataset
    python generate_dataset.py --output-dir out --history-days 430 --seed 42

Outputs (CSV): facilities, medicines, suppliers, inventory, medicine_batches,
consumption_history, purchase_orders, transport_routes
Plus: dataset_documentation.md, data_validation_report.md

Requires: numpy, pandas. Same seed + same arguments => byte-identical output.
"""
from __future__ import annotations

import argparse
import math
import os
from datetime import date, timedelta

import numpy as np
import pandas as pd

# ----------------------------------------------------------------------------------------
# Configuration (all record counts are configurable from the command line)
# ----------------------------------------------------------------------------------------
DEFAULTS = dict(
    seed=42,
    as_of="2026-12-07",        # "today" of the snapshot: inventory/batches are as of this date
    history_days=430,           # daily consumption days; history ends the day BEFORE as_of
    n_facilities=15,            # max 15 (built-in list)
    n_medicines=40,             # max 40 (built-in list)
    n_suppliers=10,             # max 10 (built-in list)
    n_historical_po=250,        # extra old purchase orders (delivered before the batch window)
    open_po_rate=0.70,          # share of below-reorder-level pairs that have an open PO
    output_dir="medrelay_dataset",
)

# ----------------------------------------------------------------------------------------
# Reference data
# ----------------------------------------------------------------------------------------
# (id, name, type, city, district, pincode, lat, lon, contact, status, demand_scale, stock_posture)
FACILITIES = [
    ("F001", "Cauvery Medical College Hospital", "Medical College Hospital", "Tiruchirappalli", "Tiruchirappalli", "620001", 10.8050, 78.6856, "Dr. R. Meenakshi Sundaram", "operational", 7.0, "sufficient"),
    ("F002", "Vaigai District Government Hospital", "Government Hospital", "Madurai", "Madurai", "625001", 9.9252, 78.1198, "Dr. K. Anandhi", "operational", 4.0, "moderate"),
    ("F003", "Marina Heights Private Hospital", "Private Hospital", "Chennai", "Chennai", "600004", 13.0339, 80.2619, "Ms. P. Deepa Raman", "operational", 3.0, "sufficient"),
    ("F004", "Noyyal Medical College Hospital", "Medical College Hospital", "Coimbatore", "Coimbatore", "641001", 11.0168, 76.9558, "Dr. V. Selvakumar", "operational", 8.0, "surplus"),
    ("F005", "Thamirabarani Government Hospital", "Government Hospital", "Tirunelveli", "Tirunelveli", "627001", 8.7139, 77.7567, "Dr. M. Jeyalakshmi", "operational", 3.5, "moderate"),
    ("F006", "Palar Community Health Centre", "Community Health Centre", "Gudiyatham", "Vellore", "632602", 12.9500, 78.8700, "Dr. T. Arul Prakash", "operational", 1.2, "moderate"),
    ("F007", "Vennar Primary Health Centre", "Primary Health Centre", "Papanasam", "Thanjavur", "614205", 10.9270, 79.2730, "Ms. S. Revathi", "operational", 0.45, "moderate"),
    ("F008", "Yercaud Foothills Private Hospital", "Private Hospital", "Salem", "Salem", "636001", 11.6643, 78.1460, "Mr. N. Karthikeyan", "operational", 2.0, "surplus"),
    ("F009", "Bhavani Riverside Government Hospital", "Government Hospital", "Erode", "Erode", "638001", 11.3410, 77.7172, "Dr. L. Saravanan", "operational", 3.5, "critical"),
    ("F010", "Nagercoil Seashore Community Health Centre", "Community Health Centre", "Nagercoil", "Kanyakumari", "629001", 8.1833, 77.4119, "Dr. A. Merlin Rose", "operational", 1.0, "critical"),
    ("F011", "Arunai Hills Primary Health Centre", "Primary Health Centre", "Tiruvannamalai", "Tiruvannamalai", "606601", 12.2253, 79.0747, "Ms. D. Poongodi", "operational", 0.4, "critical"),
    ("F012", "Harbour City Private Hospital", "Private Hospital", "Thoothukudi", "Thoothukudi", "628001", 8.7642, 78.1348, "Mr. J. Antony Raj", "operational", 2.2, "sufficient"),
    ("F013", "Ridge View Community Health Centre", "Community Health Centre", "Oddanchatram", "Dindigul", "624619", 10.4800, 77.7500, "Dr. P. Kalaiselvi", "operational", 1.1, "moderate"),
    ("F014", "Pennaiyar Government Medical College Hospital", "Medical College Hospital", "Cuddalore", "Cuddalore", "607001", 11.7480, 79.7714, "Dr. G. Rajendran", "operational", 6.0, "surplus"),
    ("F015", "Sethu Primary Health Centre", "Primary Health Centre", "Paramakudi", "Ramanathapuram", "623707", 9.5440, 78.5920, "Ms. R. Thenmozhi", "limited_operations", 0.35, "critical"),
]

RT = "Store below 25°C in a dry place"
RTL = "Store below 25°C, protect from light and moisture"
RT30 = "Store below 30°C"
CC = "Refrigerate at 2-8°C; do not freeze"
AB, AN, AD, AH, CV, GI, EM, RS, VT = ("Antibiotics", "Analgesics", "Antidiabetics", "Antihypertensives",
                                      "Cardiovascular", "Gastrointestinal", "Emergency", "Respiratory",
                                      "Vitamins & Supplements")

# (id, name, generic, brand, category, form, strength, uom, storage, essential,
#  base_daily_units_per_unit_scale, demand_pattern, unit_price_inr, shelf_life_months, seasonality(peak_doy, amplitude))
MEDICINES = [
    ("M001", "Amoxicillin 500 mg Capsule", "Amoxicillin", "", AB, "capsule", "500 mg", "capsule", RT, True, 14, "seasonal", 3.2, 24, (320, 0.30)),
    ("M002", "Amoxicillin + Clavulanic Acid 625 mg Tablet", "Amoxicillin + Clavulanic Acid", "Clavmox", AB, "tablet", "500 mg + 125 mg", "tablet", RT, True, 10, "increasing", 14.0, 24, None),
    ("M003", "Azithromycin 500 mg Tablet", "Azithromycin", "", AB, "tablet", "500 mg", "tablet", RT, True, 8, "seasonal", 18.0, 24, (320, 0.35)),
    ("M004", "Ciprofloxacin 500 mg Tablet", "Ciprofloxacin", "", AB, "tablet", "500 mg", "tablet", RT, True, 7, "stable", 4.0, 36, None),
    ("M005", "Ceftriaxone 1 g Powder for Injection", "Ceftriaxone Sodium", "Ceftrix", AB, "injection", "1 g", "vial", RTL, True, 6, "spike", 28.0, 24, None),
    ("M006", "Doxycycline 100 mg Capsule", "Doxycycline", "", AB, "capsule", "100 mg", "capsule", RT, True, 5, "declining", 2.5, 36, None),
    ("M007", "Paracetamol 500 mg Tablet", "Paracetamol", "", AN, "tablet", "500 mg", "tablet", RT, True, 60, "weekly", 0.6, 36, None),
    ("M008", "Paracetamol 125 mg/5 mL Oral Suspension", "Paracetamol", "Febrol", AN, "syrup", "125 mg/5 mL", "bottle", RTL, True, 4, "seasonal", 18.0, 24, (300, 0.30)),
    ("M009", "Ibuprofen 400 mg Tablet", "Ibuprofen", "", AN, "tablet", "400 mg", "tablet", RT, True, 20, "weekly", 1.0, 36, None),
    ("M010", "Diclofenac Sodium 50 mg Tablet", "Diclofenac Sodium", "", AN, "tablet", "50 mg", "tablet", RT, False, 12, "declining", 1.2, 36, None),
    ("M011", "Metformin 500 mg Tablet", "Metformin Hydrochloride", "", AD, "tablet", "500 mg", "tablet", RT, True, 45, "increasing", 0.9, 36, None),
    ("M012", "Glimepiride 2 mg Tablet", "Glimepiride", "", AD, "tablet", "2 mg", "tablet", RT, True, 18, "stable", 2.0, 36, None),
    ("M013", "Human Insulin Isophane 40 IU/mL Injection (10 mL vial)", "Human Insulin (Isophane)", "", AD, "injection", "40 IU/mL", "vial", CC, True, 3, "stable", 160.0, 24, None),
    ("M014", "Gliclazide 80 mg Tablet", "Gliclazide", "", AD, "tablet", "80 mg", "tablet", RT, False, 10, "declining", 2.4, 36, None),
    ("M015", "Amlodipine 5 mg Tablet", "Amlodipine Besilate", "", AH, "tablet", "5 mg", "tablet", RT, True, 40, "stable", 0.8, 36, None),
    ("M016", "Telmisartan 40 mg Tablet", "Telmisartan", "Telmisar", AH, "tablet", "40 mg", "tablet", RT, True, 20, "weekly", 3.0, 36, None),
    ("M017", "Enalapril 5 mg Tablet", "Enalapril Maleate", "", AH, "tablet", "5 mg", "tablet", RT, True, 8, "declining", 1.5, 36, None),
    ("M018", "Losartan Potassium 50 mg Tablet", "Losartan Potassium", "", AH, "tablet", "50 mg", "tablet", RT, True, 22, "stable", 2.2, 36, None),
    ("M019", "Atorvastatin 20 mg Tablet", "Atorvastatin Calcium", "", CV, "tablet", "20 mg", "tablet", RT, True, 28, "increasing", 4.0, 36, None),
    ("M020", "Aspirin 75 mg Gastro-resistant Tablet", "Aspirin", "", CV, "tablet", "75 mg", "tablet", RT, True, 30, "stable", 0.5, 36, None),
    ("M021", "Clopidogrel 75 mg Tablet", "Clopidogrel Bisulfate", "", CV, "tablet", "75 mg", "tablet", RT, True, 12, "irregular", 4.5, 36, None),
    ("M022", "Metoprolol Succinate 50 mg Extended-release Tablet", "Metoprolol Succinate", "", CV, "tablet", "50 mg", "tablet", RT, True, 14, "weekly", 5.0, 36, None),
    ("M023", "Pantoprazole 40 mg Tablet", "Pantoprazole Sodium", "", GI, "tablet", "40 mg", "tablet", RT, True, 35, "stable", 2.5, 36, None),
    ("M024", "Ondansetron 4 mg Tablet", "Ondansetron", "", GI, "tablet", "4 mg", "tablet", RT, True, 10, "spike", 3.0, 24, None),
    ("M025", "Oral Rehydration Salts (WHO formula) 20.5 g Sachet", "Oral Rehydration Salts", "", GI, "sachet", "20.5 g", "sachet", RT30, True, 12, "seasonal", 7.0, 24, (110, 0.55)),
    ("M026", "Domperidone 10 mg Tablet", "Domperidone", "", GI, "tablet", "10 mg", "tablet", RT, False, 12, "declining", 1.8, 36, None),
    ("M027", "Adrenaline (Epinephrine) 1 mg/mL Injection", "Epinephrine", "", EM, "injection", "1 mg/mL", "ampoule", RTL, True, 1.2, "spike", 14.0, 24, None),
    ("M028", "Atropine Sulfate 0.6 mg/mL Injection", "Atropine Sulfate", "", EM, "injection", "0.6 mg/mL", "ampoule", RTL, True, 1.0, "irregular", 8.0, 24, None),
    ("M029", "Hydrocortisone Sodium Succinate 100 mg Powder for Injection", "Hydrocortisone Sodium Succinate", "", EM, "injection", "100 mg", "vial", RTL, True, 2.5, "irregular", 32.0, 24, None),
    ("M030", "Diazepam 5 mg/mL Injection (2 mL ampoule)", "Diazepam", "", EM, "injection", "5 mg/mL", "ampoule", RTL, True, 1.5, "irregular", 12.0, 24, None),
    ("M031", "Sodium Chloride 0.9% w/v Intravenous Infusion 500 mL", "Sodium Chloride", "", EM, "infusion", "0.9% w/v", "bottle", RT30, True, 18, "weekly", 28.0, 24, None),
    ("M032", "Salbutamol 100 mcg/dose Inhaler (200 doses)", "Salbutamol Sulfate", "Asthavent", RS, "inhaler", "100 mcg/dose", "inhaler", RT, True, 3, "seasonal", 95.0, 24, (330, 0.40)),
    ("M033", "Montelukast 10 mg Tablet", "Montelukast Sodium", "", RS, "tablet", "10 mg", "tablet", RT, False, 12, "seasonal", 5.0, 24, (330, 0.35)),
    ("M034", "Cetirizine 10 mg Tablet", "Cetirizine Hydrochloride", "", RS, "tablet", "10 mg", "tablet", RT, True, 25, "seasonal", 0.8, 36, (340, 0.40)),
    ("M035", "Budesonide 200 mcg/dose Inhaler (200 doses)", "Budesonide", "", RS, "inhaler", "200 mcg/dose", "inhaler", RT, True, 2, "increasing", 260.0, 24, None),
    ("M036", "Folic Acid 5 mg Tablet", "Folic Acid", "", VT, "tablet", "5 mg", "tablet", RT, True, 30, "stable", 0.4, 36, None),
    ("M037", "Iron (100 mg elemental) + Folic Acid (0.5 mg) Tablet", "Ferrous Sulfate + Folic Acid", "", VT, "tablet", "100 mg + 0.5 mg", "tablet", RT, True, 40, "increasing", 0.7, 36, None),
    ("M038", "Cholecalciferol (Vitamin D3) 60000 IU Capsule", "Cholecalciferol", "", VT, "capsule", "60000 IU", "capsule", RT, False, 6, "weekly", 14.0, 24, None),
    ("M039", "Calcium Carbonate 500 mg + Vitamin D3 250 IU Tablet", "Calcium Carbonate + Cholecalciferol", "", VT, "tablet", "500 mg + 250 IU", "tablet", RT, False, 20, "declining", 2.0, 36, None),
    ("M040", "Vitamin B-Complex Tablet", "Vitamin B-Complex", "", VT, "tablet", "B1 + B2 + B6 + B12 + Niacinamide", "tablet", RT, False, 25, "irregular", 0.7, 36, None),
]

# (id, name, city, state, avg_lead_days, min_order_qty (units per order line), status)
SUPPLIERS = [
    ("S001", "Kaveri Pharma Distributors", "Tiruchirappalli", "Tamil Nadu", 5, 25, "active"),
    ("S002", "Southern Lifeline Pharma", "Chennai", "Tamil Nadu", 4, 50, "active"),
    ("S003", "Deccan MedSupply Pvt Ltd", "Bengaluru", "Karnataka", 7, 50, "active"),
    ("S004", "Coastal Cold-Chain Biologicals", "Hyderabad", "Telangana", 6, 10, "active"),
    ("S005", "Western Ghats Generics", "Coimbatore", "Tamil Nadu", 3, 50, "active"),
    ("S006", "Sunrise Critical Care Supplies", "Madurai", "Tamil Nadu", 3, 10, "active"),
    ("S007", "Bharat Essential Meds Corporation", "Hyderabad", "Telangana", 9, 100, "active"),
    ("S008", "Metro Wellness Nutraceuticals", "Pune", "Maharashtra", 10, 100, "active"),
    ("S009", "Pallava Respiratory Care", "Chennai", "Tamil Nadu", 5, 10, "probation"),
    ("S010", "Eastern Coast Medi-Logistics", "Visakhapatnam", "Andhra Pradesh", 8, 50, "inactive"),
]
CATEGORY_SUPPLIERS = {
    AB: ["S001", "S002", "S003", "S007"], AN: ["S002", "S005", "S007", "S001"],
    AD: ["S002", "S003", "S005"], AH: ["S005", "S002", "S003", "S007"],
    CV: ["S002", "S003", "S005", "S007"], GI: ["S001", "S005", "S007", "S010"],
    EM: ["S006", "S002", "S007", "S001"], RS: ["S009", "S002", "S003"],
    VT: ["S008", "S005", "S007", "S010"],
}
SUPPLIER_WEIGHTS = [0.40, 0.30, 0.20, 0.10]

HOLIDAYS = {(1, 1), (1, 14), (1, 15), (1, 16), (1, 26), (4, 14), (5, 1), (8, 15), (10, 2),
            (10, 20), (11, 8), (12, 25)}
DEMAND_LABEL = {"stable": "stable", "increasing": "increasing_trend", "declining": "declining_trend",
                "weekly": "weekly_variation", "spike": "occasional_spikes", "seasonal": "seasonal",
                "irregular": "irregular"}
GAMMA_SHAPE = {"stable": 30, "increasing": 25, "declining": 25, "weekly": 25, "seasonal": 15,
               "spike": 12, "irregular": 0.7}
DOW_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
QUARANTINE_REASONS = ["QA hold - pending lab re-test", "Cold-chain temperature deviation under review",
                      "Packaging damage - supplier inspection pending", "Regulatory sampling hold"]
EXPIRY_BUCKETS = [(3, 30, 0.07), (31, 59, 0.05), (60, 90, 0.08), (91, 180, 0.20), (181, 540, 0.60)]

# Scenario anchors (Hospital A = F009, Hospital B = F004) - see dataset_documentation.md
SCEN_A = ("F009", "M002")      # shortage: Amoxicillin+Clavulanate, rising demand, ~3 days cover
SCEN_B = ("F004", "M002")      # surplus donor of the same medicine; one big batch near expiry
SCEN_D_MED, SCEN_D_FAC = "M005", "F010"   # procurement: Ceftriaxone, network-wide tight stock
SCEN_E = ("F008", "M024")      # expiry prevention: Ondansetron overstock after a spike


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def md_table(df):
    lines = ["| " + " | ".join(map(str, df.columns)) + " |", "|" + "|".join(["---"] * len(df.columns)) + "|"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(x) for x in row) + " |")
    return "\n".join(lines)


# ----------------------------------------------------------------------------------------
# Generation
# ----------------------------------------------------------------------------------------
def week_profile(kind):
    p = {"strong": [1.35, 1.2, 1.05, 1.0, 0.95, 0.8, 0.25],
         "mild": [1.15, 1.10, 1.05, 1.0, 1.0, 0.85, 0.45],
         "flat": [1.0] * 7}[kind]
    p = np.array(p, dtype=float)
    return p / p.mean()


def generate(cfg):
    rng = np.random.default_rng(cfg["seed"])
    as_of = date.fromisoformat(cfg["as_of"])
    n_days = int(cfg["history_days"])
    start = as_of - timedelta(days=n_days)
    dates = [start + timedelta(days=i) for i in range(n_days)]      # ends as_of - 1
    facs = [dict(zip(["id", "name", "type", "city", "district", "pin", "lat", "lon", "contact", "status",
                      "scale", "posture"], f)) for f in FACILITIES[: cfg["n_facilities"]]]
    meds = [dict(zip(["id", "name", "generic", "brand", "cat", "form", "strength", "uom", "storage",
                      "essential", "base", "pattern", "price", "shelf", "seas"], m))
            for m in MEDICINES[: cfg["n_medicines"]]]
    sups = [dict(zip(["id", "name", "city", "state", "lead", "moq", "status"], s))
            for s in SUPPLIERS[: cfg["n_suppliers"]]]
    sup_by = {s["id"]: s for s in sups}
    sup_factor = {s["id"]: float(rng.uniform(0.92, 1.10)) for s in sups}
    fac_ids = {f["id"] for f in facs}

    # ---------------- consumption history ----------------
    dow = np.array([d.weekday() for d in dates])
    doy = np.array([d.timetuple().tm_yday for d in dates])
    frac = np.arange(n_days) / max(n_days - 1, 1)
    is_hol = np.array([(d.month, d.day) in HOLIDAYS for d in dates])
    events = {}
    for m in meds:
        if m["pattern"] == "spike":
            ev = []
            for _ in range(3):
                t0 = int(rng.integers(20, n_days - 15))
                ev.append((t0, float(rng.uniform(2.2, 4.0)), float(rng.uniform(3, 6))))
            events[m["id"]] = ev

    cons, info = {}, {}
    for f in facs:
        for m in meds:
            pat = m["pattern"]
            adj = 1.0
            if f["type"] == "Primary Health Centre":
                adj = 0.4 if m["cat"] == EM else (0.5 if m["id"] == "M013" else 1.0)
            elif f["type"] == "Community Health Centre" and m["form"] == "injection":
                adj = 0.7
            mu = m["base"] * f["scale"] * adj * float(np.clip(rng.lognormal(0, 0.25), 0.5, 1.8))
            g = 0.0
            if pat == "increasing":
                g = 1.15 if (f["id"], m["id"]) == SCEN_A else float(rng.uniform(0.45, 0.9))
                trend = 1 + g * frac
            elif pat == "declining":
                trend = 1 - float(rng.uniform(0.30, 0.50)) * frac
            else:
                trend = 1 + float(rng.normal(0, 0.04)) * frac
            prof = "strong" if pat == "weekly" else ("flat" if m["cat"] == EM else "mild")
            wk = week_profile(prof)[dow]
            seas = np.ones(n_days)
            if m["seas"]:
                peak, amp = m["seas"]
                seas = 1 + amp * float(rng.uniform(0.8, 1.2)) * np.cos(2 * np.pi * (doy - peak) / 365.25)
            hol = np.where(is_hol, 0.9 if m["cat"] == EM else 0.6, 1.0)
            spike = np.ones(n_days)
            if pat == "spike":
                for t0, mag, tau in events[m["id"]]:
                    if rng.random() < 0.85:
                        t1 = max(0, min(n_days - 1, t0 + int(rng.integers(-3, 4))))
                        mm = mag * float(rng.uniform(0.7, 1.3))
                        tt = np.arange(n_days) - t1
                        spike += np.where(tt >= 0, mm * np.exp(-np.clip(tt, 0, None) / tau), 0.0)
            lam = mu * trend * wk * seas * hol * spike
            if pat == "irregular":
                lam = lam / 0.65
            k = GAMMA_SHAPE[pat]
            q = rng.poisson(lam * rng.gamma(k, 1.0 / k, n_days))
            if pat == "irregular":
                q = q * (rng.random(n_days) > 0.35)
            q = q.astype(np.int64)
            cons[(f["id"], m["id"])] = q
            d28 = max(float(q[-28:].mean()), 0.15)
            info[(f["id"], m["id"])] = dict(d28=d28, d14=max(float(q[-14:].mean()), 0.15))

    cid = np.arange(1, len(cons) * n_days + 1)
    iso_dates = np.array([d.isoformat() for d in dates])
    dow_str = np.array([DOW_NAMES[i] for i in dow])
    f_col, m_col, q_col, c_col = [], [], [], []
    for (fid, mid), q in cons.items():
        f_col.append(np.full(n_days, fid)); m_col.append(np.full(n_days, mid)); q_col.append(q)
        pat = next(m["pattern"] for m in meds if m["id"] == mid)
        c_col.append(np.full(n_days, DEMAND_LABEL[pat]))
    consumption = pd.DataFrame({
        "consumption_id": ["C%07d" % i for i in cid],
        "facility_id": np.concatenate(f_col), "medicine_id": np.concatenate(m_col),
        "consumption_date": np.tile(iso_dates, len(cons)),
        "quantity_consumed": np.concatenate(q_col),
        "day_of_week": np.tile(dow_str, len(cons)),
        "demand_category": np.concatenate(c_col),
    })

    # ---------------- stock levels, thresholds, batches ----------------
    med_by = {m["id"]: m for m in meds}

    def eligible(m):
        return CATEGORY_SUPPLIERS[m["cat"]] if m["id"] != "M013" else ["S004", "S002"]
    elig_ids = {m["id"]: [s for s in eligible(m) if s in sup_by] or [sups[0]["id"]] for m in meds}

    def shelf_days(m):
        return int(round(m["shelf"] * 30.4375))

    def pick_supplier(m, d, recv):
        ids = [s for s in elig_ids[m["id"]] if not (sup_by[s]["status"] == "inactive" and (as_of - recv).days < 210)]
        if not ids:
            ids = [s for s in elig_ids[m["id"]] if sup_by[s]["status"] != "inactive"] or [sups[0]["id"]]
        ok = [s for s in ids if sup_by[s]["moq"] <= max(20, 150 * d)]
        if not ok:
            ok = [min(ids, key=lambda s: sup_by[s]["moq"])]
        w = np.array(SUPPLIER_WEIGHTS[: len(ok)], dtype=float)
        return str(rng.choice(ok, p=w / w.sum()))

    def sample_cover(posture):
        r = rng.random()
        if posture == "critical":
            if r < 0.04: return 0.0
            if r < 0.62: return float(rng.uniform(1.5, 6))
            if r < 0.87: return float(rng.uniform(7, 14))
            return float(rng.uniform(15, 25))
        if posture == "moderate":
            if r < 0.15: return float(rng.uniform(4, 9))
            if r < 0.80: return float(rng.uniform(10, 25))
            return float(rng.uniform(26, 40))
        if posture == "sufficient":
            if r < 0.10: return float(rng.uniform(10, 20))
            if r < 0.80: return float(rng.uniform(25, 50))
            return float(rng.uniform(51, 75))
        if r < 0.08: return float(rng.uniform(20, 40))
        if r < 0.48: return float(rng.uniform(60, 110))
        return float(rng.uniform(110, 170))

    def override(fid, mid):
        if (fid, mid) == SCEN_A: return dict(cover=3.0, basis="d14")
        if (fid, mid) == SCEN_B: return dict(cover=120.0, risk=True, first_days=52, first_cover_days=95)
        if (fid, mid) == SCEN_E: return dict(cover=140.0, risk=True, first_days=27, first_cover_days=100)
        if mid == SCEN_D_MED:
            return dict(cover=1.8) if fid == SCEN_D_FAC else dict(cover=float(rng.uniform(3.8, 5.6)))
        return None

    batches, pos = [], []
    po_key = [0]
    start_d = start

    def make_linked_po(fid, mid, m, sid, recv, rqty):
        r = rng.random()
        if r < 0.80: delay, cls = int(rng.integers(-1, 3)), "ok"
        elif r < 0.93: delay, cls = int(rng.integers(3, 15)), "late"
        else: delay, cls = int(rng.integers(-1, 6)), "partial"
        promised = max(2, int(round(sup_by[sid]["lead"] * rng.uniform(0.85, 1.15))))
        expected = recv - timedelta(days=delay)
        order = expected - timedelta(days=promised)
        ordered = rqty
        if cls == "partial":
            ordered = int(math.ceil(rqty / rng.uniform(0.6, 0.92) / 10.0) * 10)
            if ordered <= rqty: ordered = rqty + 10
        status = "partially_fulfilled" if cls == "partial" else ("completed" if delay <= 2 else "delayed")
        price = round(m["price"] * sup_factor[sid] * (1 + ((recv - start_d).days / 365.0) * 0.04)
                      * float(rng.uniform(0.97, 1.03)), 2)
        po_key[0] += 1
        pos.append(dict(po_key=po_key[0], facility_id=fid, supplier_id=sid, medicine_id=mid, order_date=order,
                        ordered_quantity=int(ordered), received_quantity=int(rqty), expected_delivery_date=expected,
                        actual_delivery_date=recv, order_status=status, unit_price=price, delay_days=delay))
        return po_key[0], price

    def add_batch(fid, mid, m, d, rem, expiry, recv, status, qrem_reason="", consumed_hint=0):
        sid = pick_supplier(m, d, recv)
        rq = max(int(rem + consumed_hint), sup_by[sid]["moq"] if status != "depleted" else 1)
        if status == "depleted": rq = max(rq, 1)
        mfg = expiry - timedelta(days=shelf_days(m))
        key, price = make_linked_po(fid, mid, m, sid, recv, rq)
        batches.append(dict(facility_id=fid, medicine_id=mid, quantity_received=rq, quantity_remaining=int(rem),
                            manufacturing_date=mfg, expiry_date=expiry, received_date=recv, supplier_id=sid,
                            unit_cost=price, batch_status=status, quarantine_reason=qrem_reason, po_key=key))

    inv_rows = []
    pair_state = {}
    for f in facs:
        for m in meds:
            fid, mid = f["id"], m["id"]
            d28, d14 = info[(fid, mid)]["d28"], info[(fid, mid)]["d14"]
            ov = override(fid, mid)
            cover = ov["cover"] if ov else sample_cover(f["posture"])
            basis = d14 if (ov and ov.get("basis") == "d14") else d28
            S = int(round(cover * basis))
            if cover > 0: S = max(S, 2)
            lt = float(np.mean([sup_by[s]["lead"] for s in elig_ids[mid]]))
            sdays = 7 if m["cat"] == EM else (5 if m["essential"] else 3)
            safety = max(2, int(math.ceil(d28 * sdays)))
            minimum = max(safety + 1, int(math.ceil(d28 * (sdays + 3))))
            reorder = max(minimum + 1, int(math.ceil(d28 * (sdays + lt))))
            sd = shelf_days(m)
            max_days = sd - 30
            d_eff = max(basis, 0.1)

            # ---- active batches ----
            if S > 0:
                if S <= 2: k = 1
                elif cover < 6: k = int(rng.choice([1, 2, 3], p=[.55, .35, .10]))
                elif f["posture"] == "surplus": k = int(rng.choice([2, 3, 4], p=[.3, .4, .3]))
                else: k = int(rng.choice([1, 2, 3, 4], p=[.15, .35, .3, .2]))
                k = max(1, min(k, S))
                risk = bool(ov and ov.get("risk"))
                if not risk and k >= 2 and S >= 10:
                    p = {"surplus": 0.35, "sufficient": 0.10}.get(f["posture"], 0.04)
                    if ov is None: risk = rng.random() < p
                if risk:
                    first = int(ov["first_days"]) if ov and "first_days" in ov else int(rng.integers(20, 86))
                else:
                    u, acc, first = rng.random(), 0.0, 181
                    for lo, hi, pr in EXPIRY_BUCKETS:
                        acc += pr
                        if u < acc:
                            first = int(rng.integers(lo, hi + 1)); break
                    else:
                        first = int(rng.integers(181, 541))
                days = [first]
                for _ in range(1, k):
                    days.append(days[-1] + int(rng.integers(30, 170)))
                if risk:
                    r1 = int(d_eff * ov["first_cover_days"]) if ov and "first_cover_days" in ov \
                        else int(d_eff * first * rng.uniform(1.5, 2.5))
                    r1 = max(1, min(r1, S - (k - 1)))
                    if k == 1:
                        rems = [S]
                    else:
                        parts = np.floor(rng.dirichlet(np.ones(k - 1) * 1.5) * (S - r1)).astype(int)
                        parts = np.maximum(parts, 1)
                        parts[-1] += (S - r1) - parts.sum()
                        if parts[-1] < 1:
                            parts[-1] = 1; r1 = S - parts[:-1].sum() - 1
                        rems = [r1] + [int(x) for x in parts]
                else:
                    parts = np.floor(rng.dirichlet(np.ones(k) * 1.5) * S).astype(int)
                    parts = np.maximum(parts, 1)
                    parts[-1] += S - parts.sum()
                    if parts[-1] < 1:
                        parts[-1] = 1; parts[0] = S - parts[1:].sum()
                    used_before, excess, rems = 0, 0, []
                    for i in range(k - 1):
                        cap = max(1, int(d_eff * days[i] * 0.85 - used_before))
                        r = int(min(parts[i], cap)); excess += int(parts[i]) - r
                        rems.append(r); used_before += r
                    rems.append(int(parts[-1]) + excess)
                    need = int(math.ceil(sum(rems) / (0.85 * d_eff))) + 15
                    days[-1] = max(days[-1], need, (days[-2] + 1) if k > 1 else 0)
                days = [min(x, max_days) for x in days]
                for i in range(1, k):
                    days[i] = max(days[i], days[i - 1] + 1) if days[i - 1] + 1 <= max_days else days[i]
                for rem, dd in zip(rems, days):
                    expiry = as_of + timedelta(days=int(dd))
                    max_since = sd - int(dd) - 14
                    raw = int(rng.integers(7, 221 if cover > 100 else 121))
                    since = max(1, min(raw, max_since))
                    recv = as_of - timedelta(days=since)
                    consumed = int(round(d_eff * since * rng.uniform(0.2, 0.9)))
                    add_batch(fid, mid, m, d_eff, rem, expiry, recv, "active", consumed_hint=consumed)
            else:
                since = int(rng.integers(20, 90))
                recv = as_of - timedelta(days=since)
                expiry = recv + timedelta(days=int(rng.integers(300, sd - 30)))
                add_batch(fid, mid, m, d_eff, 0, expiry, recv, "depleted",
                          consumed_hint=int(round(d_eff * since * 0.9)) + 1)

            # ---- expired (unsold leftovers kept apart from usable stock) ----
            p_exp = {"surplus": 0.26, "sufficient": 0.20}.get(f["posture"], 0.14)
            if ov is None and rng.random() < p_exp:
                ago = int(rng.integers(1, 151))
                expiry = as_of - timedelta(days=ago)
                mfg = expiry - timedelta(days=sd)
                recv = mfg + timedelta(days=int(rng.integers(14, 91)))
                recv = min(recv, expiry - timedelta(days=30))
                rem = int(round(rng.uniform(0.05, 0.35) * d_eff * 30)) + 1
                cons_window = min((expiry - recv).days, 240)
                add_batch(fid, mid, m, d_eff, rem, expiry, recv, "expired",
                          consumed_hint=int(round(d_eff * cons_window * rng.uniform(0.5, 0.95))))
            # ---- quarantined ----
            if ov is None and rng.random() < 0.035:
                dd = int(rng.integers(60, 501)); expiry = as_of + timedelta(days=dd)
                since = max(1, min(int(rng.integers(3, 41)), sd - dd - 14))
                add_batch(fid, mid, m, d_eff, int(round(rng.uniform(3, 12) * d_eff)) + 1, expiry,
                          as_of - timedelta(days=since), "quarantined",
                          qrem_reason=str(rng.choice(QUARANTINE_REASONS)))
            # ---- fully consumed recent batch (history) ----
            if ov is None and S > 0 and rng.random() < 0.15:
                since = int(rng.integers(60, 201))
                recv = as_of - timedelta(days=since)
                expiry = recv + timedelta(days=int(rng.integers(300, sd - 20)))
                add_batch(fid, mid, m, d_eff, 0, expiry, recv, "depleted",
                          consumed_hint=int(round(d_eff * rng.uniform(15, 45))) + 1)

            reserved = int(S * rng.uniform(0.0, 0.12)) if cover > 0 else 0
            if ov and ov.get("basis") == "d14": reserved = int(S * 0.05)
            lag = 0 if rng.random() < (0.6 if f["type"] == "Primary Health Centre" else 0.8) else int(rng.integers(1, 3))
            inv_rows.append(dict(facility_id=fid, medicine_id=mid, current_stock=S, reserved_stock=reserved,
                                 minimum_stock_level=minimum, safety_stock=safety, reorder_level=reorder,
                                 last_updated=as_of - timedelta(days=lag)))
            pair_state[(fid, mid)] = dict(S=S, reserved=reserved, reorder=reorder, safety=safety, d28=d28, d14=d14, lt=lt, ov=ov)

    # ---------------- open (pending / delayed) purchase orders ----------------
    def open_po(fid, mid, kind, ordered, order_d, expected, price_f=1.0, sid=None):
        m = med_by[mid]
        sid = sid or pick_supplier(m, max(pair_state[(fid, mid)]["d28"], 0.1), as_of)
        price = round(m["price"] * sup_factor[sid] * (1 + ((as_of - start_d).days / 365.0) * 0.04), 2)
        po_key[0] += 1
        delay = 0 if kind == "pending" else (as_of - expected).days
        pos.append(dict(po_key=po_key[0], facility_id=fid, supplier_id=sid, medicine_id=mid, order_date=order_d,
                        ordered_quantity=int(ordered), received_quantity=0, expected_delivery_date=expected,
                        actual_delivery_date=None, order_status=kind, unit_price=price, delay_days=int(delay)))

    forced = {SCEN_A: "A", (SCEN_D_FAC, SCEN_D_MED): "D"}
    for (fid, mid), st in pair_state.items():
        m = med_by[mid]
        key = (fid, mid)
        d28 = st["d28"]
        qty = max(sup_by[elig_ids[mid][0]]["moq"], int(math.ceil(d28 * rng.uniform(20, 45) / 10.0) * 10))
        if key in forced:
            if forced[key] == "A":
                open_po(fid, mid, "pending", int(math.ceil(st["d14"] * 30 / 10.0) * 10), as_of - timedelta(days=1),
                        as_of + timedelta(days=6), sid="S003")
            else:
                open_po(fid, mid, "delayed", qty, as_of - timedelta(days=13), as_of - timedelta(days=6), sid="S001")
            continue
        if st["ov"] is not None and key in (SCEN_B, SCEN_E):
            continue
        below = st["S"] - st["reserved"] <= st["reorder"]
        if (below and rng.random() < cfg["open_po_rate"]) or (not below and rng.random() < 0.03):
            lead = max(2, int(round(np.mean([sup_by[s]["lead"] for s in elig_ids[mid]]))))
            if rng.random() < 0.62:
                od = as_of - timedelta(days=int(rng.integers(0, lead + 1)))
                exp = max(od + timedelta(days=lead), as_of + timedelta(days=int(rng.integers(1, 4))))
                open_po(fid, mid, "pending", qty, od, exp)
            else:
                exp = as_of - timedelta(days=int(rng.integers(1, 15)))
                open_po(fid, mid, "delayed", qty, exp - timedelta(days=lead), exp)

    # ---------------- older historical purchase orders (no matching live batch) ----------------
    pair_keys = list(pair_state.keys())
    w = np.array([math.sqrt(next(f["scale"] for f in facs if f["id"] == k[0])) for k in pair_keys])
    w /= w.sum()
    for _ in range(int(cfg["n_historical_po"])):
        fid, mid = pair_keys[int(rng.choice(len(pair_keys), p=w))]
        m = med_by[mid]
        d = max(pair_state[(fid, mid)]["d28"], 0.1)
        order = as_of - timedelta(days=int(rng.integers(165, 471)))
        ids = [s for s in elig_ids[mid] if not (sup_by[s]["status"] == "inactive" and (as_of - order).days < 210)]
        ids = [s for s in ids if sup_by[s]["moq"] <= max(20, 150 * d)] or ids
        sid = str(rng.choice(ids))
        promised = max(2, int(round(sup_by[sid]["lead"] * rng.uniform(0.85, 1.15))))
        expected = order + timedelta(days=promised)
        qty = max(sup_by[sid]["moq"], int(math.ceil(d * rng.uniform(25, 70) / 10.0) * 10))
        r = rng.random()
        recvq, actual, status = qty, None, "completed"
        if r < 0.78: delay = int(rng.integers(-1, 3))
        elif r < 0.90: delay = int(rng.integers(3, 15)); status = "delayed"
        elif r < 0.97:
            delay = int(rng.integers(-1, 6)); status = "partially_fulfilled"
            recvq = max(1, int(qty * rng.uniform(0.55, 0.9)))
        else:
            delay, status, recvq = 0, "cancelled", 0
        if status != "cancelled": actual = expected + timedelta(days=delay)
        price = round(m["price"] * sup_factor[sid] * (1 + ((order - start_d).days / 365.0) * 0.04)
                      * float(rng.uniform(0.97, 1.03)), 2)
        po_key[0] += 1
        pos.append(dict(po_key=po_key[0], facility_id=fid, supplier_id=sid, medicine_id=mid, order_date=order,
                        ordered_quantity=int(qty), received_quantity=int(recvq), expected_delivery_date=expected,
                        actual_delivery_date=actual, order_status=status, unit_price=price,
                        delay_days=int(delay)))

    # ---------------- assemble tables ----------------
    po_df = pd.DataFrame(pos).sort_values(["order_date", "facility_id", "medicine_id", "po_key"]).reset_index(drop=True)
    po_df.insert(0, "purchase_order_id", ["PO%05d" % (i + 1) for i in range(len(po_df))])
    key_to_po = dict(zip(po_df["po_key"], po_df["purchase_order_id"]))

    b_df = pd.DataFrame(batches)
    b_df["purchase_order_id"] = b_df["po_key"].map(key_to_po)
    b_df = b_df.sort_values(["facility_id", "medicine_id", "received_date", "expiry_date"]).reset_index(drop=True)
    b_df.insert(0, "batch_id", ["B%05d" % (i + 1) for i in range(len(b_df))])
    b_df.insert(3, "batch_number", ["%s-%s-%05d" % (r.medicine_id, r.manufacturing_date.strftime("%y%m"), i + 1)
                                    for i, r in enumerate(b_df.itertuples())])
    b_df = b_df[["batch_id", "facility_id", "medicine_id", "batch_number", "quantity_received", "quantity_remaining",
                 "manufacturing_date", "expiry_date", "received_date", "supplier_id", "unit_cost", "batch_status",
                 "quarantine_reason", "purchase_order_id"]]

    inv = pd.DataFrame(inv_rows)
    act = b_df[b_df.batch_status == "active"].groupby(["facility_id", "medicine_id"]).quantity_remaining.sum()
    exq = b_df[b_df.batch_status == "expired"].groupby(["facility_id", "medicine_id"]).quantity_remaining.sum()
    qua = b_df[b_df.batch_status == "quarantined"].groupby(["facility_id", "medicine_id"]).quantity_remaining.sum()
    idx = pd.MultiIndex.from_frame(inv[["facility_id", "medicine_id"]])
    inv["quarantined_stock"] = qua.reindex(idx).fillna(0).astype(int).values
    inv["expired_stock_pending_disposal"] = exq.reindex(idx).fillna(0).astype(int).values
    inv["current_stock"] = act.reindex(idx).fillna(0).astype(int).values   # reconciles by construction
    inv["reserved_stock"] = np.minimum(inv["reserved_stock"], inv["current_stock"])
    inv.insert(0, "inventory_id", ["INV%04d" % (i + 1) for i in range(len(inv))])
    inv = inv[["inventory_id", "facility_id", "medicine_id", "current_stock", "reserved_stock", "minimum_stock_level",
               "safety_stock", "reorder_level", "last_updated", "quarantined_stock", "expired_stock_pending_disposal"]]

    fac_df = pd.DataFrame([{"facility_id": f["id"], "facility_name": f["name"], "facility_type": f["type"],
                            "city": f["city"], "district": f["district"], "state": "Tamil Nadu",
                            "pincode": f["pin"], "latitude": f["lat"], "longitude": f["lon"],
                            "contact_person": f["contact"], "operational_status": f["status"]} for f in facs])
    med_df = pd.DataFrame([{"medicine_id": m["id"], "medicine_name": m["name"], "generic_name": m["generic"],
                            "brand_name": m["brand"], "category": m["cat"], "dosage_form": m["form"],
                            "strength": m["strength"], "unit_of_measure": m["uom"],
                            "storage_requirement": m["storage"],
                            "essential_medicine_flag": "Y" if m["essential"] else "N"} for m in meds])
    sup_df = pd.DataFrame([{"supplier_id": s["id"], "supplier_name": s["name"], "city": s["city"], "state": s["state"],
                            "average_lead_time_days": s["lead"], "minimum_order_quantity": s["moq"],
                            "supplier_status": s["status"]} for s in sups])

    # ---------------- transport routes (all directed pairs) ----------------
    rr = []
    ftype = {f["id"]: f["type"] for f in facs}
    forced_active = {"F004", "F009", "F010", "F008", "F005", "F012"}
    for a in facs:
        for b in facs:
            if a["id"] == b["id"]: continue
            gc = haversine(a["lat"], a["lon"], b["lat"], b["lon"])
            km = round(gc * (float(rng.uniform(1.30, 1.45)) if gc < 150 else float(rng.uniform(1.18, 1.32))), 1)
            hub = ftype[a["id"]] == "Medical College Hospital"
            truck = km > 150
            mode = ("refrigerated_" if hub else "road_") + ("truck" if truck else "van")
            speed = 32.0 if truck else 38.0
            hrs = round(km / speed * float(rng.uniform(0.95, 1.08)) + 0.75, 1)
            rate = {"road_van": 18, "road_truck": 26, "refrigerated_van": 30, "refrigerated_truck": 38}[mode]
            cost = round(450 + rate * km * float(rng.uniform(0.95, 1.05)), 2)
            r = rng.random()
            status = "active" if r < 0.88 else ("limited" if r < 0.97 else "suspended")
            if a["id"] in forced_active and b["id"] in forced_active: status = "active"
            rr.append(dict(source_facility_id=a["id"], destination_facility_id=b["id"], distance_km=km,
                           estimated_transport_hours=hrs, transport_cost=cost, transport_mode=mode, route_status=status))
    route_df = pd.DataFrame(rr)
    route_df.insert(0, "route_id", ["R%03d" % (i + 1) for i in range(len(route_df))])

    po_df = po_df[["purchase_order_id", "facility_id", "supplier_id", "medicine_id", "order_date", "ordered_quantity",
                   "received_quantity", "expected_delivery_date", "actual_delivery_date", "order_status",
                   "unit_price", "delay_days"]]
    for df, cols in [(b_df, ["manufacturing_date", "expiry_date", "received_date"]),
                     (inv, ["last_updated"]),
                     (po_df, ["order_date", "expected_delivery_date", "actual_delivery_date"])]:
        for c in cols:
            df[c] = df[c].map(lambda x: x.isoformat() if isinstance(x, date) else x)
    return dict(facilities=fac_df, medicines=med_df, suppliers=sup_df, inventory=inv, medicine_batches=b_df,
                consumption_history=consumption, purchase_orders=po_df, transport_routes=route_df)


# ----------------------------------------------------------------------------------------
# Validation report
# ----------------------------------------------------------------------------------------
def fefo_waste(batch_list, d, as_of):
    used_before, out = 0.0, []
    for exp, rem in sorted(batch_list):
        days = (exp - as_of).days
        used = min(rem, max(0.0, d * days - used_before))
        out.append(max(0.0, rem - used)); used_before += used
    return out


def validate(out_dir, cfg):
    as_of = date.fromisoformat(cfg["as_of"])
    rd = lambda n: pd.read_csv(os.path.join(out_dir, n + ".csv"), keep_default_na=False, na_values=[""])
    T = {n: rd(n) for n in ["facilities", "medicines", "suppliers", "inventory", "medicine_batches",
                            "consumption_history", "purchase_orders", "transport_routes"]}
    fac, med, sup, inv, bat, con, po, rt = (T[k] for k in ["facilities", "medicines", "suppliers", "inventory",
                                                           "medicine_batches", "consumption_history",
                                                           "purchase_orders", "transport_routes"])
    for df, cols in [(bat, ["manufacturing_date", "expiry_date", "received_date"]),
                     (po, ["order_date", "expected_delivery_date", "actual_delivery_date"]),
                     (con, ["consumption_date"]), (inv, ["last_updated"])]:
        for c in cols: df[c] = pd.to_datetime(df[c])
    L = ["# MedRelay - Data Validation Report", "",
         "Generated by `generate_dataset.py` by re-reading the CSV files written to disk. "
         f"Snapshot date (`as_of`): **{as_of}**, seed **{cfg['seed']}**. All data is synthetic.", ""]

    L += ["## 1. Record counts", "", md_table(pd.DataFrame(
        [(k, len(v), len(v.columns)) for k, v in T.items()], columns=["file", "rows", "columns"])), ""]

    rows = []
    for k, v in T.items():
        for c, n in v.isna().sum().items():
            if n: rows.append((k, c, int(n)))
    L += ["## 2. Missing values", "",
          "Only columns with blanks are listed. All blanks below are by design (optional or not-applicable fields).", "",
          md_table(pd.DataFrame(rows, columns=["file", "column", "blank_values"])), ""]

    pk = {"facilities": "facility_id", "medicines": "medicine_id", "suppliers": "supplier_id", "inventory": "inventory_id",
          "medicine_batches": "batch_id", "consumption_history": "consumption_id", "purchase_orders": "purchase_order_id",
          "transport_routes": "route_id"}
    rows = [(k, pk[k], int(v[pk[k]].duplicated().sum()), int(v.duplicated().sum())) for k, v in T.items()]
    rows.append(("inventory", "(facility_id, medicine_id)", int(inv.duplicated(["facility_id", "medicine_id"]).sum()), "-"))
    rows.append(("consumption_history", "(facility_id, medicine_id, consumption_date)",
                 int(con.duplicated(["facility_id", "medicine_id", "consumption_date"]).sum()), "-"))
    rows.append(("medicine_batches", "batch_number", int(bat.batch_number.duplicated().sum()), "-"))
    rows.append(("transport_routes", "(source, destination)", int(rt.duplicated(["source_facility_id", "destination_facility_id"]).sum()), "-"))
    L += ["## 3. Duplicate records", "", md_table(pd.DataFrame(rows, columns=["file", "key checked", "duplicate keys", "fully duplicated rows"])), ""]

    F, M, S = set(fac.facility_id), set(med.medicine_id), set(sup.supplier_id)
    fk = [("inventory.facility_id", inv.facility_id, F), ("inventory.medicine_id", inv.medicine_id, M),
          ("medicine_batches.facility_id", bat.facility_id, F), ("medicine_batches.medicine_id", bat.medicine_id, M),
          ("medicine_batches.supplier_id", bat.supplier_id, S),
          ("medicine_batches.purchase_order_id", bat.purchase_order_id, set(po.purchase_order_id)),
          ("consumption_history.facility_id", con.facility_id, F), ("consumption_history.medicine_id", con.medicine_id, M),
          ("purchase_orders.facility_id", po.facility_id, F), ("purchase_orders.supplier_id", po.supplier_id, S),
          ("purchase_orders.medicine_id", po.medicine_id, M),
          ("transport_routes.source_facility_id", rt.source_facility_id, F),
          ("transport_routes.destination_facility_id", rt.destination_facility_id, F)]
    L += ["## 4. Foreign-key integrity", "", md_table(pd.DataFrame(
        [(n, len(s), int((~s.isin(ref)).sum())) for n, s, ref in fk],
        columns=["foreign key", "rows checked", "invalid references"])), ""]

    neg = [("inventory", c, int((inv[c] < 0).sum())) for c in ["current_stock", "reserved_stock", "minimum_stock_level", "safety_stock", "reorder_level", "quarantined_stock", "expired_stock_pending_disposal"]]
    neg += [("medicine_batches", c, int((bat[c] < 0).sum())) for c in ["quantity_received", "quantity_remaining", "unit_cost"]]
    neg += [("consumption_history", "quantity_consumed", int((con.quantity_consumed < 0).sum()))]
    neg += [("purchase_orders", c, int((po[c] < 0).sum())) for c in ["ordered_quantity", "received_quantity", "unit_price"]]
    L += ["## 5. Negative quantities", "", md_table(pd.DataFrame(neg, columns=["file", "column", "negative values"])), ""]

    active = bat[bat.batch_status == "active"]
    expd = bat[bat.batch_status == "expired"]
    pj = bat.merge(po, on="purchase_order_id", suffixes=("", "_po"))
    dc = [("batch: manufacturing_date < expiry_date (violations)", int((bat.manufacturing_date >= bat.expiry_date).sum())),
          ("batch: manufacturing_date <= received_date (violations)", int((bat.manufacturing_date > bat.received_date).sum())),
          ("batch: received_date <= as_of (violations)", int((bat.received_date > pd.Timestamp(as_of)).sum())),
          ("batch: active batches with expiry < as_of (violations)", int((active.expiry_date < pd.Timestamp(as_of)).sum())),
          ("batch: expired batches with expiry >= as_of (violations)", int((expd.expiry_date >= pd.Timestamp(as_of)).sum())),
          ("batch: quantity_remaining <= quantity_received (violations)", int((bat.quantity_remaining > bat.quantity_received).sum())),
          ("PO: expected_delivery_date >= order_date (violations)", int((po.expected_delivery_date < po.order_date).sum())),
          ("PO: actual_delivery_date >= order_date (violations)", int((po.actual_delivery_date < po.order_date).sum())),
          ("PO: received_quantity <= ordered_quantity (violations)", int((po.received_quantity > po.ordered_quantity).sum())),
          ("PO: open orders (pending/delayed) have no actual delivery or received qty (violations)",
           int(((po.order_status.isin(["pending", "delayed"])) & po.actual_delivery_date.notna() & (po.received_quantity == 0)).sum())),
          ("batch<->PO: batch received_date == PO actual_delivery_date (violations)", int((pj.received_date != pj.actual_delivery_date).sum())),
          ("batch<->PO: batch received_date >= PO order_date (violations)", int((pj.received_date < pj.order_date).sum())),
          ("batch<->PO: quantity_received == PO received_quantity (violations)", int((pj.quantity_received != pj.received_quantity).sum())),
          ("batch<->PO: same facility, medicine, supplier (violations)",
           int(((pj.facility_id != pj.facility_id_po) | (pj.medicine_id != pj.medicine_id_po) | (pj.supplier_id != pj.supplier_id_po)).sum())),
          ("consumption: date range", f"{con.consumption_date.min().date()} to {con.consumption_date.max().date()}"),
          ("consumption: any date >= as_of (future leakage)", int((con.consumption_date >= pd.Timestamp(as_of)).sum())),
          ("consumption: day_of_week matches date (violations)",
           int((con.consumption_date.dt.day_name() != con.day_of_week).sum())),
          ("inventory: reserved_stock <= current_stock (violations)", int((inv.reserved_stock > inv.current_stock).sum())),
          ("inventory: safety_stock <= minimum_stock_level <= reorder_level (violations)",
           int(((inv.safety_stock > inv.minimum_stock_level) | (inv.minimum_stock_level > inv.reorder_level)).sum()))]
    L += ["## 6. Date and logic consistency", "", md_table(pd.DataFrame(dc, columns=["check", "result"])), ""]

    g = lambda st: bat[bat.batch_status == st].groupby(["facility_id", "medicine_id"]).quantity_remaining.sum()
    r = inv.set_index(["facility_id", "medicine_id"])
    rec = pd.DataFrame({"inv_current": r.current_stock, "batch_active": g("active"),
                        "inv_quarantined": r.quarantined_stock, "batch_quarantined": g("quarantined"),
                        "inv_expired": r.expired_stock_pending_disposal, "batch_expired": g("expired")}).fillna(0)
    rec.columns = ["inv_current", "batch_active", "inv_quarantined", "batch_quarantined", "inv_expired", "batch_expired"]
    L += ["## 7. Inventory-to-batch reconciliation", "",
          "Rule: `inventory.current_stock` = sum of `quantity_remaining` over batches with `batch_status = active` "
          "(usable, unexpired, not quarantined). Quarantined and expired stock is excluded from `current_stock` and "
          "reported separately in `quarantined_stock` and `expired_stock_pending_disposal`. `reserved_stock` is a subset "
          "of `current_stock` (allocated to pending issues/transfers); available = current - reserved.", "",
          md_table(pd.DataFrame([
              ("current_stock vs active batches", len(rec), int((rec.inv_current != rec.batch_active).sum()), int(rec.inv_current.sum()), int(rec.batch_active.sum())),
              ("quarantined_stock vs quarantined batches", len(rec), int((rec.inv_quarantined != rec.batch_quarantined).sum()), int(rec.inv_quarantined.sum()), int(rec.batch_quarantined.sum())),
              ("expired_stock vs expired batches", len(rec), int((rec.inv_expired != rec.batch_expired).sum()), int(rec.inv_expired.sum()), int(rec.batch_expired.sum()))],
              columns=["comparison", "facility-medicine pairs", "mismatched pairs", "inventory total", "batch total"])), ""]

    # distributions
    d28 = con[con.consumption_date >= pd.Timestamp(as_of) - pd.Timedelta(days=28)].groupby(["facility_id", "medicine_id"]).quantity_consumed.mean().clip(lower=0.15)
    iv = inv.set_index(["facility_id", "medicine_id"]).join(d28.rename("d28"))
    iv["cover"] = (iv.current_stock - iv.reserved_stock) / iv.d28
    iv["status"] = pd.cut(iv.cover, [-1, 0.0001, 7, 14, 45, 1e9], labels=["stock-out (0 d)", "critical (<7 d)", "low (7-14 d)", "adequate (14-45 d)", "surplus (>45 d)"])
    L += ["## 8. Distribution checks", "", "### Days of cover (available stock / last-28-day mean daily use)", "",
          md_table(iv.status.value_counts().reindex(["stock-out (0 d)", "critical (<7 d)", "low (7-14 d)", "adequate (14-45 d)", "surplus (>45 d)"]).rename_axis("band").reset_index(name="pairs")), "",
          "### Cover by facility (median days)", "",
          md_table(iv.reset_index().groupby("facility_id").cover.median().round(1).reset_index(name="median_cover_days")), ""]
    bk = pd.cut((active.expiry_date - pd.Timestamp(as_of)).dt.days, [-1, 30, 59, 90, 180, 10000],
                labels=["0-30 d", "31-59 d", "60-90 d", "91-180 d", ">180 d"]).value_counts().reindex(["0-30 d", "31-59 d", "60-90 d", "91-180 d", ">180 d"])
    L += ["### Active batches by time to expiry", "", md_table(bk.rename_axis("expires in").reset_index(name="batches")), "",
          "### Batches by status", "", md_table(bat.batch_status.value_counts().rename_axis("status").reset_index(name="batches")), "",
          "### Purchase orders by status", "", md_table(po.order_status.value_counts().rename_axis("status").reset_index(name="orders")), "",
          "### Consumption by demand category", "",
          md_table(con.groupby("demand_category").agg(rows=("quantity_consumed", "size"), zero_day_share=("quantity_consumed", lambda s: round(float((s == 0).mean()), 3)),
                                                      mean_daily_qty=("quantity_consumed", lambda s: round(float(s.mean()), 2))).reset_index()), ""]

    # forecastability sanity check (28-day holdout; train strictly before holdout)
    n = con.consumption_date.nunique()
    piv = con.pivot_table(index="consumption_date", columns=["facility_id", "medicine_id"], values="quantity_consumed")
    tr, te = piv.iloc[:-28], piv.iloc[-28:]
    ma7 = np.tile(tr.iloc[-7:].mean().values, (28, 1))
    wd = np.vstack([tr.iloc[-28:].iloc[[i for i in range(28) if tr.iloc[-28:].index[i].weekday() == d.weekday()]].mean().values for d in te.index])
    cat = con.drop_duplicates(["facility_id", "medicine_id"]).set_index(["facility_id", "medicine_id"]).demand_category
    rows = []
    for c in sorted(cat.unique()):
        cols = [i for i, k in enumerate(piv.columns) if cat[k] == c]
        a = te.values[:, cols]
        rows.append((c, round(float(np.abs(a - ma7[:, cols]).sum() / max(a.sum(), 1)), 3), round(float(np.abs(a - wd[:, cols]).sum() / max(a.sum(), 1)), 3)))
    L += ["### Baseline forecastability check (28-day holdout, trained only on earlier days)", "",
          "WAPE = sum|error| / sum(actual). A weekday-aware 4-week average beating a flat 7-day moving average confirms "
          "learnable weekly structure in the weekly/stable groups.", "",
          md_table(pd.DataFrame(rows, columns=["demand_category", "WAPE 7-day moving average", "WAPE weekday-aware 4-week avg"])), ""]

    # ---------------- scenarios ----------------
    L += ["## 9. Scenario verification (computed from the generated records)", ""]
    pr = po.set_index(["facility_id", "medicine_id"])
    def pair(f, m): return iv.loc[(f, m)]
    d14 = con[con.consumption_date >= pd.Timestamp(as_of) - pd.Timedelta(days=14)].groupby(["facility_id", "medicine_id"]).quantity_consumed.mean()
    dp14 = con[(con.consumption_date >= pd.Timestamp(as_of) - pd.Timedelta(days=28)) & (con.consumption_date < pd.Timestamp(as_of) - pd.Timedelta(days=14))].groupby(["facility_id", "medicine_id"]).quantity_consumed.mean()
    openpo = po[po.order_status.isin(["pending", "delayed"])]

    def scen(title, ok, lines):
        L.extend([f"### {title} - {'PASS' if ok else 'FAIL'}", ""] + lines + [""])

    # A
    A_f, A_m = SCEN_A
    if A_f in set(fac.facility_id) and A_m in set(med.medicine_id):
        avail = pair(A_f, A_m).current_stock - pair(A_f, A_m).reserved_stock
        dd = d14[(A_f, A_m)]; growth = dd / dp14[(A_f, A_m)]
        so_days = avail / dd; so_date = as_of + timedelta(days=int(so_days))
        p = openpo[(openpo.facility_id == A_f) & (openpo.medicine_id == A_m)].iloc[0]
        ok = so_date < pd.Timestamp(p.expected_delivery_date).date()
        nA = int(((iv.cover < 7) & (d14 / dp14 > 1.1).reindex(iv.index).fillna(False)).sum())
        scen("Scenario A - shortage (Hospital A = " + A_f + ", medicine " + A_m + ")", ok, [
            f"- Available stock {int(avail)} (current {int(pair(A_f, A_m).current_stock)}, reserved {int(pair(A_f, A_m).reserved_stock)}); "
            f"safety stock {int(inv.set_index(['facility_id','medicine_id']).loc[(A_f, A_m)].safety_stock)}",
            f"- Last-14-day mean use {dd:.1f}/day vs {dp14[(A_f, A_m)]:.1f}/day in the 14 days before (growth x{growth:.2f})",
            f"- Projected stock-out: {so_date} (about {so_days:.1f} days); earliest replenishment {p.purchase_order_id} "
            f"({p.order_status}, supplier {p.supplier_id}) expected {pd.Timestamp(p.expected_delivery_date).date()}",
            f"- Network-wide pairs with cover < 7 days and rising demand (>10%): {nA}"])
    # B / C
    B_f, B_m = SCEN_B
    if B_f in set(fac.facility_id) and A_f in set(fac.facility_id):
        bb = active[(active.facility_id == B_f) & (active.medicine_id == B_m)].sort_values("expiry_date")
        db = float(iv.loc[(B_f, B_m)].d28)
        waste = fefo_waste([(e.date(), q) for e, q in zip(bb.expiry_date, bb.quantity_remaining)], db, as_of)
        first = bb.iloc[0]
        inv_i = inv.set_index(["facility_id", "medicine_id"])
        cov = float(iv.loc[(B_f, B_m)].cover)
        scen("Scenario B - surplus (Hospital B = " + B_f + ", medicine " + B_m + ")", cov > 90 and waste[0] > 0, [
            f"- Available cover {cov:.0f} days vs safety stock {int(inv_i.loc[(B_f, B_m)].safety_stock)} units; mean use {db:.1f}/day",
            f"- Batch {first.batch_id} ({int(first.quantity_remaining)} units) expires {first.expiry_date.date()} "
            f"({(first.expiry_date.date() - as_of).days} days); expected consumption by then {db * (first.expiry_date.date() - as_of).days:.0f} -> "
            f"projected waste {waste[0]:.0f} units (FEFO)"])
        # C
        rte = rt[(rt.source_facility_id == B_f) & (rt.destination_facility_id == A_f)].iloc[0]
        need = max(0, math.ceil(dd * 14 - avail))
        keep = inv_i.loc[(B_f, B_m)].safety_stock + math.ceil(db * 3)
        avail_b = inv_i.loc[(B_f, B_m)].current_stock - inv_i.loc[(B_f, B_m)].reserved_stock
        transferable = max(0, int(avail_b - keep))
        ok = transferable >= need and rte.route_status == "active"
        scen("Scenario C - redistribution (B -> A)", ok, [
            f"- A needs {need} units to reach 14 days of cover; B can transfer up to {transferable} while keeping safety stock + 3 days of own demand ({int(keep)})",
            f"- Route {rte.route_id}: {rte.distance_km} km, {rte.estimated_transport_hours} h, {rte.transport_mode}, cost {rte.transport_cost}, status {rte.route_status}",
            f"- B's next-expiring batch ({first.batch_id}) would still have {(first.expiry_date.date() - as_of).days - math.ceil(rte.estimated_transport_hours / 24)} days of shelf life on arrival"])
    # D
    Df, Dm = SCEN_D_FAC, SCEN_D_MED
    if Df in set(fac.facility_id) and Dm in set(med.medicine_id):
        inv_i = inv.set_index(["facility_id", "medicine_id"])
        r0 = inv_i.loc[(Df, Dm)]
        dD = d14[(Df, Dm)]
        availD = r0.current_stock - r0.reserved_stock
        needD = max(0, math.ceil(r0.reorder_level + dD * 3 - availD))
        tot, rows = 0, []
        for f in fac.facility_id:
            if f == Df: continue
            rr = inv_i.loc[(f, Dm)]
            keep = rr.safety_stock + math.ceil(float(iv.loc[(f, Dm)].d28) * 3)
            tr_ = max(0, int(rr.current_stock - rr.reserved_stock - keep))
            route = rt[(rt.source_facility_id == f) & (rt.destination_facility_id == Df)].iloc[0]
            if route.route_status != "suspended": tot += tr_
            rows.append((f, int(rr.current_stock), int(rr.safety_stock), tr_, route.route_status, route.distance_km))
        sd = openpo[(openpo.facility_id == Df) & (openpo.medicine_id == Dm)]
        scen("Scenario D - procurement (" + Df + ", medicine " + Dm + ")", tot < needD, [
            f"- {Df} available {int(availD)} vs target {needD + int(availD)} (reorder level {int(r0.reorder_level)} + 3 days demand); shortfall {needD}",
            f"- Total transferable from all other facilities (after their safety stock + 3 days): {tot} -> "
            f"{'insufficient, purchase required' if tot < needD else 'sufficient'}",
            f"- Existing order(s) already late: {', '.join(sd.purchase_order_id.tolist())} (status delayed) - consider an alternate supplier", "",
            md_table(pd.DataFrame(rows, columns=["donor", "current_stock", "safety_stock", "transferable", "route_status", "km"]).head(8))])
    # E
    Ef, Em = SCEN_E
    if Ef in set(fac.facility_id) and Em in set(med.medicine_id):
        be = active[(active.facility_id == Ef) & (active.medicine_id == Em)].sort_values("expiry_date")
        de = float(iv.loc[(Ef, Em)].d28)
        w_ = fefo_waste([(e.date(), q) for e, q in zip(be.expiry_date, be.quantity_remaining)], de, as_of)
        b0 = be.iloc[0]
        total_risk = 0
        for (f, m_), grp in active.groupby(["facility_id", "medicine_id"]):
            ww = fefo_waste([(e.date(), q) for e, q in zip(grp.expiry_date, grp.quantity_remaining)], float(iv.loc[(f, m_)].d28), as_of)
            total_risk += sum(1 for x in ww if x > 0)
        scen("Scenario E - expiry prevention (" + Ef + ", medicine " + Em + ")", w_[0] > 0, [
            f"- Batch {b0.batch_id}: {int(b0.quantity_remaining)} units expire {b0.expiry_date.date()} ({(b0.expiry_date.date() - as_of).days} days); "
            f"normal use ({de:.1f}/day) consumes about {de * (b0.expiry_date.date() - as_of).days:.0f} -> {w_[0]:.0f} units projected to expire unused",
            f"- Network-wide: {total_risk} active batches are projected (FEFO at 28-day mean demand) to leave unused units at expiry"])
    L += ["## 10. Result", "",
          "All integrity checks above must show 0 violations; any non-zero count in sections 3-7 indicates a generator defect.", ""]
    with open(os.path.join(out_dir, "data_validation_report.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


# ----------------------------------------------------------------------------------------
# Documentation
# ----------------------------------------------------------------------------------------
DOCS = {
    "facilities": ("Fictional healthcare facilities across Tamil Nadu (real cities/pincodes, fictional names and people).", "facility_id", "", [
        ("facility_id", "string", "Primary key (F001...)"), ("facility_name", "string", "Fictional facility name"),
        ("facility_type", "string", "Government Hospital, Private Hospital, Primary Health Centre, Medical College Hospital, Community Health Centre"),
        ("city", "string", "City/town"), ("district", "string", "Tamil Nadu district"), ("state", "string", "Always Tamil Nadu"),
        ("pincode", "string", "6-digit postal code (string to keep format)"), ("latitude", "float", "Decimal degrees"),
        ("longitude", "float", "Decimal degrees"), ("contact_person", "string", "Fictional contact name"),
        ("operational_status", "string", "operational or limited_operations")]),
    "medicines": ("Catalogue of 40 commonly used medicines. Identity (name, strength, form, unit) is fixed here and referenced by ID everywhere else.", "medicine_id", "", [
        ("medicine_id", "string", "Primary key (M001...)"), ("medicine_name", "string", "Generic name with strength and dosage form"),
        ("generic_name", "string", "Active ingredient(s)"), ("brand_name", "string", "Optional fictional brand; blank when generic"),
        ("category", "string", "Antibiotics, Analgesics, Antidiabetics, Antihypertensives, Cardiovascular, Gastrointestinal, Emergency, Respiratory, Vitamins & Supplements"),
        ("dosage_form", "string", "tablet, capsule, syrup, injection, infusion, inhaler, sachet"), ("strength", "string", "Per-unit strength"),
        ("unit_of_measure", "string", "Unit used for ALL quantities of this medicine (tablet, capsule, bottle, vial, ampoule, inhaler, sachet)"),
        ("storage_requirement", "string", "Storage condition; cold-chain items say 2-8°C"),
        ("essential_medicine_flag", "string", "Y/N - treated as an essential medicine in this dataset (illustrative, not an official list)")]),
    "suppliers": ("Fictional suppliers with lead time and minimum order quantity.", "supplier_id", "", [
        ("supplier_id", "string", "Primary key (S001...)"), ("supplier_name", "string", "Fictional name"), ("city", "string", "City"),
        ("state", "string", "State"), ("average_lead_time_days", "integer", "Typical order-to-delivery days"),
        ("minimum_order_quantity", "integer", "Minimum units per order line"), ("supplier_status", "string", "active, probation, inactive (inactive supplier appears only on older orders)")]),
    "inventory": ("Current stock snapshot at `as_of` for every facility-medicine pair (full 15 x 40 grid).", "inventory_id",
                  "facility_id -> facilities; medicine_id -> medicines", [
        ("inventory_id", "string", "Primary key (INV0001...)"), ("facility_id", "string", "FK"), ("medicine_id", "string", "FK"),
        ("current_stock", "integer", "Usable stock = sum of remaining quantity in ACTIVE batches (excludes expired and quarantined)"),
        ("reserved_stock", "integer", "Part of current_stock allocated to pending issues/transfers (<= current_stock)"),
        ("minimum_stock_level", "integer", "Minimum desirable stock (safety days + 3 days of demand)"),
        ("safety_stock", "integer", "Buffer never to be given away (3/5/7 days of demand for non-essential/essential/emergency)"),
        ("reorder_level", "integer", "Stock level at which to reorder (demand x (safety days + average supplier lead time))"),
        ("last_updated", "date", "ISO date of last stock update (0-2 days before as_of)"),
        ("quarantined_stock", "integer", "Extra column: units in quarantined batches (held, not usable, not in current_stock)"),
        ("expired_stock_pending_disposal", "integer", "Extra column: units in expired batches (not usable, not in current_stock)")]),
    "medicine_batches": ("Batch-level stock with expiry. Contains active, expired, quarantined and depleted batches; every batch links to the purchase order that delivered it.", "batch_id",
                         "facility_id -> facilities; medicine_id -> medicines; supplier_id -> suppliers; purchase_order_id -> purchase_orders", [
        ("batch_id", "string", "Primary key (B00001...)"), ("facility_id", "string", "FK"), ("medicine_id", "string", "FK"),
        ("batch_number", "string", "Manufacturer-style batch label, unique"), ("quantity_received", "integer", "Units delivered (equals the PO received_quantity)"),
        ("quantity_remaining", "integer", "Units still held in this batch"), ("manufacturing_date", "date", "Before received_date and expiry_date"),
        ("expiry_date", "date", "Batch expiry"), ("received_date", "date", "Equals the PO actual_delivery_date"),
        ("supplier_id", "string", "FK"), ("unit_cost", "float", "INR per unit; equals PO unit_price"),
        ("batch_status", "string", "active = usable; expired = past expiry, awaiting disposal; quarantined = on hold; depleted = fully consumed (kept for history)"),
        ("quarantine_reason", "string", "Only for quarantined batches"), ("purchase_order_id", "string", "FK to the delivering order")]),
    "consumption_history": ("Daily consumption per facility-medicine pair, one row per day, ending the day before as_of. No predictions, no future rows.", "consumption_id",
                            "facility_id -> facilities; medicine_id -> medicines", [
        ("consumption_id", "string", "Primary key (C0000001...)"), ("facility_id", "string", "FK"), ("medicine_id", "string", "FK"),
        ("consumption_date", "date", "ISO date"), ("quantity_consumed", "integer", "Units dispensed/issued that day (>= 0, zero days occur)"),
        ("day_of_week", "string", "Monday..Sunday"),
        ("demand_category", "string", "Generating pattern of the pair: stable, increasing_trend, declining_trend, weekly_variation, occasional_spikes, seasonal, irregular")]),
    "purchase_orders": ("Historical and open procurement. Orders that delivered the live batches are included, plus older orders and open pending/delayed orders.", "purchase_order_id",
                        "facility_id -> facilities; supplier_id -> suppliers; medicine_id -> medicines", [
        ("purchase_order_id", "string", "Primary key (PO00001...)"), ("facility_id", "string", "FK"), ("supplier_id", "string", "FK"), ("medicine_id", "string", "FK"),
        ("order_date", "date", "Order placed"), ("ordered_quantity", "integer", "Units ordered"), ("received_quantity", "integer", "Units received (0 for open/cancelled)"),
        ("expected_delivery_date", "date", "Promised delivery"), ("actual_delivery_date", "date", "Blank until delivered / when cancelled"),
        ("order_status", "string", "completed (full, <=2 days late); delayed (full but >2 days late, OR open and past expected date); partially_fulfilled (delivered short); pending (open, not yet due); cancelled"),
        ("unit_price", "float", "INR per unit"), ("delay_days", "integer", "actual - expected (for open delayed orders: as_of - expected; 0 for pending/cancelled)")]),
    "transport_routes": ("Directed transport links between every pair of facilities (N x (N-1)).", "route_id",
                         "source_facility_id, destination_facility_id -> facilities", [
        ("route_id", "string", "Primary key (R001...)"), ("source_facility_id", "string", "FK"), ("destination_facility_id", "string", "FK"),
        ("distance_km", "float", "Great-circle distance x road factor (1.30-1.45 under 150 km, 1.18-1.32 beyond)"), ("estimated_transport_hours", "float", "Distance / average speed + 0.75 h handling"),
        ("transport_cost", "float", "INR: 450 base + per-km rate by mode"),
        ("transport_mode", "string", "road_van, road_truck, refrigerated_van, refrigerated_truck (refrigerated when source is a medical college hospital hub)"),
        ("route_status", "string", "active, limited, suspended")]),
}


def write_docs(out_dir, cfg, tables):
    L = ["# MedRelay - Dataset Documentation", "",
         "All data is **synthetic**. Facility names, people, suppliers, quantities and costs are fictional and do not describe "
         "real hospitals or patients. No patient-level data exists in any file.", "",
         f"Snapshot date (`as_of`) = **{cfg['as_of']}**; random seed = **{cfg['seed']}**; consumption history = **{cfg['history_days']} days** "
         "ending the day before the snapshot.", "", "## Files and record counts", "",
         md_table(pd.DataFrame([(k + ".csv", len(v)) for k, v in tables.items()], columns=["file", "rows"])), ""]
    for name, (desc, pk, fk, cols) in DOCS.items():
        L += [f"## {name}.csv", "", desc, "", f"- **Primary key:** `{pk}`", f"- **Foreign keys:** {fk or 'none'}", "",
              md_table(pd.DataFrame(cols, columns=["column", "type", "definition"])), ""]
    L += ["## Relationships", "",
          "- `inventory` is 1 row per (facility, medicine); its stock is the sum of that pair's active `medicine_batches`.",
          "- `medicine_batches` -> `purchase_orders` (many batches never share an order; each batch has exactly one delivering order).",
          "- `consumption_history` has one row per (facility, medicine, day).",
          "- `transport_routes` connects facilities; `purchase_orders` connects facilities, suppliers and medicines.", "",
          "## Generation assumptions", "",
          "1. **Demand model:** daily units = base demand x facility size x per-pair noise x trend x weekday profile x seasonality x holiday dip x spike multiplier, "
          "drawn from an over-dispersed (gamma-Poisson) distribution, so zero days appear naturally for low-volume pairs.",
          "2. **Patterns by medicine:** stable, increasing, declining, weekly, spike-prone, seasonal and irregular (intermittent) patterns are assigned per medicine "
          "and recorded per row in `demand_category`. Seasonality follows the north-east monsoon (respiratory/antibiotic/fever) and summer (ORS). "
          "Outbreak spikes are shared across facilities for the same medicine (with offsets).",
          "3. **Consumption is uncensored demand:** stock-outs do not suppress consumption history.",
          "4. **Stock levels are posture-driven, not random:** each facility has a posture (critical, moderate, sufficient, surplus) that sets the days-of-cover distribution of its pairs; "
          "thresholds (safety, minimum, reorder) derive from last-28-day demand, essential status and supplier lead time.",
          "5. **Batches reconcile with inventory:** `current_stock` = sum of active batch remainders. Expired and quarantined units are held in separate batches and in separate inventory columns, never in `current_stock`.",
          "6. **FEFO consumption logic:** for normal pairs the earliest-expiry batch is sized so it can be consumed before expiry; for surplus-prone pairs some earliest batches are deliberately oversized (expiry risk).",
          "7. **Batch <-> PO linkage:** each batch is delivered by one PO (same facility, medicine, supplier, quantity, price, delivery date). Older fully consumed batches are not retained, so older orders in `purchase_orders` have no batch rows.",
          "8. **Supplier eligibility** depends on medicine category; cold-chain insulin comes only from the cold-chain suppliers; the inactive supplier appears only on orders older than 210 days.",
          "9. **Transport:** distances are great-circle distance times a road factor; routes exist for every directed facility pair; a few are limited/suspended.",
          "10. **Currency:** INR. **Dates:** ISO `YYYY-MM-DD`. **Quantities:** integers in each medicine's `unit_of_measure`.",
          "11. **Forecasting hygiene:** consumption ends at as_of - 1; there is no prediction file and no feature uses data after a row's date. Hold out the final weeks for validation and use time-ordered splits.", "",
          "## Scenario anchor records", "",
          "The five scenarios are supported by real rows (computed proof in `data_validation_report.md`, section 9):", "",
          f"- **A - shortage:** facility `{SCEN_A[0]}` (Hospital A), medicine `{SCEN_A[1]}`: rising demand, about 3 days of cover, replenishment order due after projected stock-out.",
          f"- **B - surplus:** facility `{SCEN_B[0]}` (Hospital B), same medicine: about 120 days of cover and a large batch expiring in about 52 days.",
          f"- **C - redistribution:** route `{SCEN_B[0]}` -> `{SCEN_A[0]}` in `transport_routes` (active); B keeps its safety stock after transferring.",
          f"- **D - procurement:** facility `{SCEN_D_FAC}`, medicine `{SCEN_D_MED}`: stock below safety, every other facility is at or below its own safety buffer, existing order is delayed.",
          f"- **E - expiry prevention:** facility `{SCEN_E[0]}`, medicine `{SCEN_E[1]}`: batch expiring in about 27 days holds far more than normal use can consume.", "",
          "Many other pairs also exhibit these situations naturally. Scenario anchors require facilities F004/F008/F009/F010 and medicines M002/M005/M024; "
          "if you reduce `--n-facilities` or `--n-medicines` below those, the scenario sections are skipped.", "",
          "## Configurable parameters", "",
          "`--seed`, `--as-of`, `--history-days`, `--n-facilities` (<=15), `--n-medicines` (<=40), `--n-suppliers` (<=10), "
          "`--n-historical-po`, `--open-po-rate`, `--output-dir`. Inventory = facilities x medicines; batch and order counts follow from the stock logic."]
    with open(os.path.join(out_dir, "dataset_documentation.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser(description="Generate the MedRelay synthetic dataset")
    ap.add_argument("--seed", type=int, default=DEFAULTS["seed"])
    ap.add_argument("--as-of", default=DEFAULTS["as_of"])
    ap.add_argument("--history-days", type=int, default=DEFAULTS["history_days"])
    ap.add_argument("--n-facilities", type=int, default=DEFAULTS["n_facilities"])
    ap.add_argument("--n-medicines", type=int, default=DEFAULTS["n_medicines"])
    ap.add_argument("--n-suppliers", type=int, default=DEFAULTS["n_suppliers"])
    ap.add_argument("--n-historical-po", type=int, default=DEFAULTS["n_historical_po"])
    ap.add_argument("--open-po-rate", type=float, default=DEFAULTS["open_po_rate"])
    ap.add_argument("--output-dir", default=DEFAULTS["output_dir"])
    a = ap.parse_args()
    cfg = dict(seed=a.seed, as_of=a.as_of, history_days=a.history_days, n_facilities=min(a.n_facilities, len(FACILITIES)),
               n_medicines=min(a.n_medicines, len(MEDICINES)), n_suppliers=min(a.n_suppliers, len(SUPPLIERS)),
               n_historical_po=a.n_historical_po, open_po_rate=a.open_po_rate)
    os.makedirs(a.output_dir, exist_ok=True)
    tables = generate(cfg)
    for name, df in tables.items():
        df.to_csv(os.path.join(a.output_dir, name + ".csv"), index=False, encoding="utf-8")
        print(f"{name}.csv: {len(df):,} rows")
    write_docs(a.output_dir, cfg, tables)
    validate(a.output_dir, cfg)
    print("Wrote dataset_documentation.md and data_validation_report.md")


if __name__ == "__main__":
    main()
