from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import math

from django.db.models import F, Sum

from forecasting.models import ForecastResult, StockoutPrediction
from inventory.models import Inventory
from procurement.models import PurchaseOrder


@dataclass
class RecipientCandidate:
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    medicine_category: str
    available_stock: int
    safety_stock: int
    reorder_level: int
    target_demand_14d: int
    shortage_quantity: int
    estimated_stockout_date: date | None
    days_until_stockout: int | None
    severity: str
    incoming_po_date: date | None
    incoming_po_qty: int


def get_recipient_candidates(
    *,
    reference_date: date,
    target_coverage_days: int = 14,
    min_transfer_lead_days: int = 1,
) -> list[RecipientCandidate]:
    """Identify facilities with projected medicine shortages needing redistribution.

    Shortage calculation:
      target_stock = safety_stock + ceil(forecast_demand over target_coverage_days)
      If a confirmed PO arrives on or before min_transfer_lead_days (or resolves the
      shortage before a transfer could arrive), that PO is accounted for so we do
      not recommend redundant transfers.
      shortage_quantity = max(0, target_stock - available_stock - eligible_early_po)
    """
    preds = (
        StockoutPrediction.objects.select_related('facility', 'medicine')
        .filter(
            risk_level__in=[
                StockoutPrediction.RiskLevel.CRITICAL,
                StockoutPrediction.RiskLevel.HIGH,
                StockoutPrediction.RiskLevel.MEDIUM,
            ]
        )
        .order_by('days_until_stockout', 'facility_id', 'medicine_id')
    )

    # Forecast demand over target_coverage_days
    cov_end = reference_date + timedelta(days=target_coverage_days - 1)
    fcst_qs = (
        ForecastResult.objects.filter(
            forecast_date__gte=reference_date,
            forecast_date__lte=cov_end,
        )
        .values('facility_id', 'medicine_id')
        .annotate(total_demand=Sum('predicted_daily_consumption'))
    )
    demand_map = {
        (row['facility_id'], row['medicine_id']): float(row['total_demand'] or 0.0)
        for row in fcst_qs
    }

    # Open POs arriving within target_coverage_days
    po_qs = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ],
        expected_delivery_date__gte=reference_date,
        expected_delivery_date__lte=cov_end,
        ordered_quantity__gt=F('received_quantity'),
    ).order_by('expected_delivery_date').values(
        'facility_id',
        'medicine_id',
        'expected_delivery_date',
        'ordered_quantity',
        'received_quantity',
    )

    early_po_qty: dict[tuple[str, str], int] = defaultdict(int)
    earliest_po: dict[tuple[str, str], tuple[date, int]] = {}
    early_cutoff = reference_date + timedelta(days=min_transfer_lead_days)

    for row in po_qs:
        key = (row['facility_id'], row['medicine_id'])
        outstanding = max(0, int(row['ordered_quantity']) - int(row['received_quantity']))
        if outstanding <= 0:
            continue
        if key not in earliest_po:
            earliest_po[key] = (row['expected_delivery_date'], outstanding)
        if row['expected_delivery_date'] <= early_cutoff:
            early_po_qty[key] += outstanding

    recipients: list[RecipientCandidate] = []
    for pred in preds:
        key = (pred.facility_id, pred.medicine_id)
        cov_demand = int(math.ceil(demand_map.get(key, 0.0)))
        target_stock = pred.safety_stock + cov_demand
        early_po = early_po_qty.get(key, 0)

        shortage_qty = max(0, target_stock - pred.available_stock - early_po)
        if shortage_qty <= 0:
            continue

        po_info = earliest_po.get(key)
        # Skip if an incoming PO arrives before stockout AND resolves the entire shortfall
        if pred.incoming_po_before_stockout and po_info and po_info[1] >= shortage_qty:
            continue

        recipients.append(
            RecipientCandidate(
                facility_id=pred.facility_id,
                facility_name=pred.facility.facility_name,
                medicine_id=pred.medicine_id,
                medicine_name=pred.medicine.medicine_name,
                medicine_category=pred.medicine.category,
                available_stock=pred.available_stock,
                safety_stock=pred.safety_stock,
                reorder_level=pred.reorder_level,
                target_demand_14d=cov_demand,
                shortage_quantity=shortage_qty,
                estimated_stockout_date=pred.estimated_stockout_date,
                days_until_stockout=pred.days_until_stockout,
                severity=pred.risk_level,
                incoming_po_date=po_info[0] if po_info else pred.next_po_date,
                incoming_po_qty=po_info[1] if po_info else pred.next_po_quantity,
            )
        )

    return recipients
