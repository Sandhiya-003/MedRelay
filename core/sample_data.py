"""Sample telemetry dataset for the MedRelay foundation dashboard.

All values in this module are clearly labelled simulated data for initial UI
verification and layout demonstration. They do not represent real hospital
or pharmacy records.
"""


def get_supply_overview_data() -> dict:
    """Return structured sample data for the Supply Overview dashboard."""
    summary_metrics = [
        {
            'label': 'Registered Facilities',
            'value': '24',
            'detail': '18 acute care · 6 regional clinics',
            'trend': '+2 onboarded (30d)',
            'status': 'neutral',
            'icon': 'building',
        },
        {
            'label': 'Medicines Tracked',
            'value': '1,482',
            'detail': 'Essential formulary SKUs',
            'trend': '98.4% telemetry sync',
            'status': 'healthy',
            'icon': 'pill',
        },
        {
            'label': 'Shortage Alerts',
            'value': '7',
            'detail': '3 critical · 4 watch threshold',
            'trend': 'Across 5 facilities',
            'status': 'critical',
            'icon': 'alert-triangle',
        },
        {
            'label': 'Expiry Risks',
            'value': '19',
            'detail': 'Batches within 30-day window',
            'trend': 'Est. $14.2k value at risk',
            'status': 'warning',
            'icon': 'clock',
        },
    ]

    medicine_inventory = [
        {
            'sku': 'MED-1042',
            'name': 'Amoxicillin 500mg Capsules',
            'category': 'Antibiotic',
            'storage': 'Ambient',
            'stock_units': '14,200',
            'par_level': '12,000',
            'days_on_hand': 26,
            'status': 'Adequate',
            'status_tone': 'healthy',
        },
        {
            'sku': 'MED-2089',
            'name': 'Insulin Glargine 100 U/mL Pen',
            'category': 'Endocrine',
            'storage': 'Cold Chain (2–8°C)',
            'stock_units': '640',
            'par_level': '1,100',
            'days_on_hand': 6,
            'status': 'Critical',
            'status_tone': 'critical',
        },
        {
            'sku': 'MED-3115',
            'name': 'Epinephrine 1mg/mL Ampoule',
            'category': 'Emergency / ICU',
            'storage': 'Ambient',
            'stock_units': '980',
            'par_level': '1,400',
            'days_on_hand': 9,
            'status': 'Low Stock',
            'status_tone': 'warning',
        },
        {
            'sku': 'MED-4018',
            'name': 'Ceftriaxone 1g IV Vial',
            'category': 'Antibiotic',
            'storage': 'Ambient',
            'stock_units': '4,850',
            'par_level': '4,500',
            'days_on_hand': 21,
            'status': 'Adequate',
            'status_tone': 'healthy',
        },
        {
            'sku': 'MED-5074',
            'name': 'Salbutamol 100mcg Inhaler',
            'category': 'Respiratory',
            'storage': 'Ambient',
            'stock_units': '1,120',
            'par_level': '1,600',
            'days_on_hand': 11,
            'status': 'Low Stock',
            'status_tone': 'warning',
        },
        {
            'sku': 'MED-6102',
            'name': 'Heparin Sodium 5,000 U/mL',
            'category': 'Anticoagulant',
            'storage': 'Ambient',
            'stock_units': '310',
            'par_level': '900',
            'days_on_hand': 4,
            'status': 'Critical',
            'status_tone': 'critical',
        },
    ]

    facility_summary = [
        {
            'name': 'Northside Regional Medical Center',
            'code': 'FAC-001',
            'type': 'Tertiary Hospital',
            'stock_health': 91,
            'critical_skus': 1,
            'expiring_batches': 4,
            'last_sync': '12 mins ago',
        },
        {
            'name': 'Valley District Pharmacy Hub',
            'code': 'FAC-004',
            'type': 'Central Depot',
            'stock_health': 96,
            'critical_skus': 0,
            'expiring_batches': 6,
            'last_sync': '4 mins ago',
        },
        {
            'name': 'St. Jude Community Clinic',
            'code': 'FAC-009',
            'type': 'Outpatient Clinic',
            'stock_health': 72,
            'critical_skus': 3,
            'expiring_batches': 2,
            'last_sync': '18 mins ago',
        },
        {
            'name': 'Harborview General Hospital',
            'code': 'FAC-012',
            'type': 'Acute Care',
            'stock_health': 84,
            'critical_skus': 2,
            'expiring_batches': 5,
            'last_sync': '9 mins ago',
        },
        {
            'name': 'Mercy Rural Health Center',
            'code': 'FAC-019',
            'type': 'Regional Clinic',
            'stock_health': 78,
            'critical_skus': 1,
            'expiring_batches': 2,
            'last_sync': '27 mins ago',
        },
    ]

    shortage_alerts = [
        {
            'medicine': 'Heparin Sodium 5,000 U/mL',
            'facility': 'St. Jude Community Clinic',
            'days_remaining': '4 days',
            'current_vs_par': '45 / 180 units',
            'severity': 'Critical',
            'severity_tone': 'critical',
        },
        {
            'medicine': 'Insulin Glargine 100 U/mL Pen',
            'facility': 'Harborview General Hospital',
            'days_remaining': '6 days',
            'current_vs_par': '110 / 260 units',
            'severity': 'Critical',
            'severity_tone': 'critical',
        },
        {
            'medicine': 'Epinephrine 1mg/mL Ampoule',
            'facility': 'Mercy Rural Health Center',
            'days_remaining': '7 days',
            'current_vs_par': '64 / 140 units',
            'severity': 'Critical',
            'severity_tone': 'critical',
        },
        {
            'medicine': 'Salbutamol 100mcg Inhaler',
            'facility': 'Northside Regional Medical Center',
            'days_remaining': '11 days',
            'current_vs_par': '210 / 320 units',
            'severity': 'Watch',
            'severity_tone': 'warning',
        },
    ]

    inventory_trend = {
        'labels': ['Nov 08', 'Nov 13', 'Nov 18', 'Nov 23', 'Nov 28', 'Dec 03', 'Dec 07'],
        'actual_stock_index': [94, 92, 89, 91, 87, 85, 88],
        'target_par_index': [95, 95, 95, 95, 95, 95, 95],
        'consumption_index': [78, 81, 84, 80, 86, 88, 83],
    }

    notifications = [
        {
            'title': 'Critical stock threshold reached',
            'detail': 'Heparin Sodium 5,000 U/mL at St. Jude Community Clinic (4 days on hand).',
            'time': '14m ago',
            'tone': 'critical',
        },
        {
            'title': '30-day expiry batch flagged',
            'detail': '6 batches at Valley District Pharmacy Hub enter FEFO priority window.',
            'time': '1h ago',
            'tone': 'warning',
        },
        {
            'title': 'Telemetry sync completed',
            'detail': 'All 24 registered facilities reported nightly inventory snapshots.',
            'time': '3h ago',
            'tone': 'healthy',
        },
    ]

    return {
        'summary_metrics': summary_metrics,
        'medicine_inventory': medicine_inventory,
        'facility_summary': facility_summary,
        'shortage_alerts': shortage_alerts,
        'inventory_trend': inventory_trend,
        'notifications': notifications,
    }
