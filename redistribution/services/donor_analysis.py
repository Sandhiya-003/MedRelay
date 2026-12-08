from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import math

from django.db.models import F, Sum

from forecasting.models import ForecastResult
from inventory.models import Inventory, MedicineBatch
from procurement.models import PurchaseOrder
from redistribution.models import RedistributionProposal, RedistributionProposalItem


@dataclass
class DonorCandidate:
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    usable_stock: int
    batch_usable_stock: int
    projected_demand: int
    safety_stock: int
    incoming_po_before_dispatch: int
    transferable_surplus: int


def get_donor_candidates(
    *,
    reference_date: date,
    prep_days: int = 1,
    protection_days: int = 7,
    default_transit_days: int = 1,
) -> dict[tuple[str, str], DonorCandidate]:
    """Identify facility-medicine pairs with safe transferable surplus.

    Formula:
      Available stock = Current stock - Reserved stock
      Usable stock = min(Available stock, sum of active unexpired non-quarantined batches)
      Projected donor requirement = Forecast demand over (prep_days + transit_days + protection_days)
      Safe transferable surplus = max(0, Usable stock + confirmed_PO_before_dispatch
                                         - Projected donor requirement - Safety stock - already_approved_outbound)
    """
    inventories = Inventory.objects.select_related('facility', 'medicine').all()

    # Sum active unexpired non-quarantined batch quantities per (facility, medicine)
    batch_totals_qs = (
        MedicineBatch.objects.filter(
            batch_status=MedicineBatch.BatchStatus.ACTIVE,
            expiry_date__gte=reference_date,
            quantity_remaining__gt=0,
        )
        .values('facility_id', 'medicine_id')
        .annotate(total_qty=Sum('quantity_remaining'))
    )
    batch_usable_map = {
        (row['facility_id'], row['medicine_id']): int(row['total_qty'] or 0)
        for row in batch_totals_qs
    }

    # Sum forecast demand over donor window [reference_date, reference_date + window_days - 1]
    window_days = prep_days + default_transit_days + protection_days
    window_end = reference_date + timedelta(days=window_days - 1)
    fcst_qs = (
        ForecastResult.objects.filter(
            forecast_date__gte=reference_date,
            forecast_date__lte=window_end,
        )
        .values('facility_id', 'medicine_id')
        .annotate(total_demand=Sum('predicted_daily_consumption'))
    )
    demand_map = {
        (row['facility_id'], row['medicine_id']): float(row['total_demand'] or 0.0)
        for row in fcst_qs
    }

    # Confirmed incoming POs arriving before dispatch
    dispatch_cutoff = reference_date + timedelta(days=prep_days)
    po_qs = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ],
        expected_delivery_date__gte=reference_date,
        expected_delivery_date__lte=dispatch_cutoff,
        ordered_quantity__gt=F('received_quantity'),
    ).values('facility_id', 'medicine_id', 'ordered_quantity', 'received_quantity')

    po_before_dispatch: dict[tuple[str, str], int] = defaultdict(int)
    for row in po_qs:
        outstanding = max(0, int(row['ordered_quantity']) - int(row['received_quantity']))
        po_before_dispatch[(row['facility_id'], row['medicine_id'])] += outstanding

    # Already-approved (not yet dispatched) outbound proposals must not be double-allocated
    approved_qs = (
        RedistributionProposal.objects.filter(status=RedistributionProposal.Status.APPROVED)
        .values('source_facility_id', 'medicine_id')
        .annotate(committed=Sum('proposed_quantity'))
    )
    approved_map = {
        (row['source_facility_id'], row['medicine_id']): int(row['committed'] or 0)
        for row in approved_qs
    }

    donors: dict[tuple[str, str], DonorCandidate] = {}
    for inv in inventories:
        key = (inv.facility_id, inv.medicine_id)
        avail = inv.available_stock
        batch_usable = batch_usable_map.get(key, 0)
        usable = min(avail, batch_usable)
        if usable <= 0:
            continue

        proj_demand = int(math.ceil(demand_map.get(key, 0.0)))
        incoming_po = po_before_dispatch.get(key, 0)
        committed = approved_map.get(key, 0)

        surplus = max(0, usable + incoming_po - proj_demand - inv.safety_stock - committed)
        if surplus <= 0:
            continue

        donors[key] = DonorCandidate(
            facility_id=inv.facility_id,
            facility_name=inv.facility.facility_name,
            medicine_id=inv.medicine_id,
            medicine_name=inv.medicine.medicine_name,
            usable_stock=usable,
            batch_usable_stock=batch_usable,
            projected_demand=proj_demand,
            safety_stock=inv.safety_stock,
            incoming_po_before_dispatch=incoming_po,
            transferable_surplus=surplus,
        )

    return donors


def get_approved_batch_commitments() -> dict[str, int]:
    """Return quantities already committed per source_batch_id on APPROVED proposals."""
    rows = (
        RedistributionProposalItem.objects.filter(
            proposal__status=RedistributionProposal.Status.APPROVED
        )
        .values('source_batch_id')
        .annotate(committed=Sum('proposed_quantity'))
    )
    return {row['source_batch_id']: int(row['committed'] or 0) for row in rows}
