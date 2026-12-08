from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import math

from django.db.models import F, Sum

from forecasting.models import ForecastResult, StockoutPrediction
from inventory.models import Inventory, MedicineBatch
from procurement.models import ProcurementRecommendation, PurchaseOrder
from procurement.services.supplier_ranking import (
    build_supplier_evidence_index,
    rank_suppliers_for_medicine,
)
from redistribution.models import RedistributionProposal


@dataclass
class RequirementEvaluation:
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    medicine_category: str
    current_usable_stock: int
    reserved_stock: int
    safety_stock: int
    forecasted_demand_lead_time: int
    forecasted_demand_coverage: int
    target_stock: int
    confirmed_incoming_po_qty: int
    redistribution_incoming_qty: int
    redistribution_outgoing_qty: int
    projected_stock_position: int
    required_quantity: int
    recommended_order_quantity: int
    supplier_moq: int
    selected_supplier_id: str | None
    selected_supplier_name: str | None
    estimated_unit_price: Decimal | None
    estimated_total_cost: Decimal | None
    expected_delivery_date: date | None
    risk_level: str
    resolution_classification: str
    supplier_ranking: list[dict]
    explanation: str


def _build_explanation(ev: dict) -> str:
    parts = [
        f"{ev['facility_name']} ({ev['facility_id']}) holds {ev['current_usable_stock']:,} usable units of "
        f"{ev['medicine_name']} (reserved: {ev['reserved_stock']:,}; safety stock: {ev['safety_stock']:,}).",
    ]
    if ev['resolution_classification'] == ProcurementRecommendation.ResolutionClass.INSUFFICIENT_FORECAST_DATA:
        parts.append('Forecast data is unavailable for this facility-medicine pair; flagged for manual review.')
        return ' '.join(parts)

    parts.append(
        f"Target stock for {ev['target_coverage_days']}-day coverage is {ev['target_stock']:,} units "
        f"(safety {ev['safety_stock']:,} + {ev['forecasted_demand_coverage']:,} forecast demand)."
    )
    parts.append(
        f"Confirmed incoming POs: {ev['confirmed_incoming_po_qty']:,}; "
        f"approved/dispatched incoming transfers: {ev['redistribution_incoming_qty']:,}; "
        f"approved outgoing commitments: {ev['redistribution_outgoing_qty']:,}; "
        f"projected position: {ev['projected_stock_position']:,} units."
    )
    if ev['required_quantity'] == 0:
        parts.append('Projected supply is sufficient; no additional procurement is required.')
    elif ev['selected_supplier_id']:
        parts.append(
            f"Remaining deficit is {ev['required_quantity']:,} units. "
            f"Recommended order: {ev['recommended_order_quantity']:,} units from {ev['selected_supplier_name']} "
            f"({ev['selected_supplier_id']}), expected delivery {ev['expected_delivery_date'].isoformat()}."
        )
    else:
        parts.append(
            f"Remaining deficit is {ev['required_quantity']:,} units, but no eligible active supplier "
            f"with historical supply evidence was found."
        )
    return ' '.join(parts)


def evaluate_facility_medicine_requirements(
    *,
    reference_date: date,
    target_coverage_days: int = 30,
    facility_id: str | None = None,
    medicine_id: str | None = None,
) -> list[RequirementEvaluation]:
    """Calculate net procurement requirements after usable stock, POs, and redistribution."""
    inv_qs = Inventory.objects.select_related('facility', 'medicine').order_by('facility_id', 'medicine_id')
    if facility_id:
        inv_qs = inv_qs.filter(facility_id=facility_id)
    if medicine_id:
        inv_qs = inv_qs.filter(medicine_id=medicine_id)
    inventories = list(inv_qs)
    if not inventories:
        return []

    # Active unexpired non-quarantined batches
    batch_qs = MedicineBatch.objects.filter(
        batch_status=MedicineBatch.BatchStatus.ACTIVE,
        expiry_date__gte=reference_date,
        quantity_remaining__gt=0,
    )
    if facility_id:
        batch_qs = batch_qs.filter(facility_id=facility_id)
    if medicine_id:
        batch_qs = batch_qs.filter(medicine_id=medicine_id)
    batch_map = {
        (r['facility_id'], r['medicine_id']): int(r['total_qty'] or 0)
        for r in batch_qs.values('facility_id', 'medicine_id').annotate(total_qty=Sum('quantity_remaining'))
    }

    # Stockout risk map
    pred_qs = StockoutPrediction.objects.all()
    if facility_id:
        pred_qs = pred_qs.filter(facility_id=facility_id)
    if medicine_id:
        pred_qs = pred_qs.filter(medicine_id=medicine_id)
    risk_map = {
        (r['facility_id'], r['medicine_id']): r['risk_level']
        for r in pred_qs.values('facility_id', 'medicine_id', 'risk_level')
    }

    # Forecast demand for [reference_date, reference_date + target_coverage_days - 1]
    cov_end = reference_date + timedelta(days=target_coverage_days - 1)
    fcst_qs = ForecastResult.objects.filter(
        forecast_date__gte=reference_date,
        forecast_date__lte=cov_end,
    )
    if facility_id:
        fcst_qs = fcst_qs.filter(facility_id=facility_id)
    if medicine_id:
        fcst_qs = fcst_qs.filter(medicine_id=medicine_id)

    fcst_daily_map: dict[tuple[str, str], list[tuple[date, float]]] = defaultdict(list)
    for row in fcst_qs.values('facility_id', 'medicine_id', 'forecast_date', 'predicted_daily_consumption'):
        fcst_daily_map[(row['facility_id'], row['medicine_id'])].append(
            (row['forecast_date'], float(row['predicted_daily_consumption']))
        )

    # Confirmed incoming Purchase Orders (outstanding qty only, excluding cancelled)
    po_qs = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ],
        expected_delivery_date__gte=reference_date,
        expected_delivery_date__lte=cov_end,
        ordered_quantity__gt=F('received_quantity'),
    )
    if facility_id:
        po_qs = po_qs.filter(facility_id=facility_id)
    if medicine_id:
        po_qs = po_qs.filter(medicine_id=medicine_id)

    incoming_po_map: dict[tuple[str, str], int] = defaultdict(int)
    for row in po_qs.values('facility_id', 'medicine_id', 'ordered_quantity', 'received_quantity'):
        incoming_po_map[(row['facility_id'], row['medicine_id'])] += max(
            0, int(row['ordered_quantity']) - int(row['received_quantity'])
        )

    # Redistribution lifecycle integration:
    # - Incoming: approved or dispatched (not yet received into destination inventory)
    # - Outgoing: approved only (dispatched was already deducted from source inventory)
    in_red_qs = RedistributionProposal.objects.filter(
        status__in=[
            RedistributionProposal.Status.APPROVED,
            RedistributionProposal.Status.DISPATCHED,
        ]
    )
    out_red_qs = RedistributionProposal.objects.filter(
        status=RedistributionProposal.Status.APPROVED
    )
    in_red_map = {
        (r['destination_facility_id'], r['medicine_id']): int(r['total_qty'] or 0)
        for r in in_red_qs.values('destination_facility_id', 'medicine_id').annotate(
            total_qty=Sum('proposed_quantity')
        )
    }
    out_red_map = {
        (r['source_facility_id'], r['medicine_id']): int(r['total_qty'] or 0)
        for r in out_red_qs.values('source_facility_id', 'medicine_id').annotate(
            total_qty=Sum('proposed_quantity')
        )
    }

    evidence_index = build_supplier_evidence_index()
    ranked_cache: dict[str, list[dict]] = {}
    evaluations: list[RequirementEvaluation] = []

    for inv in inventories:
        key = (inv.facility_id, inv.medicine_id)
        avail_inv = inv.available_stock
        usable_stock = min(avail_inv, batch_map.get(key, 0))
        risk_level = risk_map.get(key, ProcurementRecommendation.RiskLevel.LOW)

        fcst_rows = fcst_daily_map.get(key, [])
        incoming_po_qty = incoming_po_map.get(key, 0)
        red_in_qty = in_red_map.get(key, 0)
        red_out_qty = out_red_map.get(key, 0)
        projected_pos = usable_stock + incoming_po_qty + red_in_qty - red_out_qty

        if not fcst_rows:
            expl = _build_explanation(
                {
                    'facility_name': inv.facility.facility_name,
                    'facility_id': inv.facility_id,
                    'medicine_name': inv.medicine.medicine_name,
                    'current_usable_stock': usable_stock,
                    'reserved_stock': inv.reserved_stock,
                    'safety_stock': inv.safety_stock,
                    'resolution_classification': ProcurementRecommendation.ResolutionClass.INSUFFICIENT_FORECAST_DATA,
                }
            )
            evaluations.append(
                RequirementEvaluation(
                    facility_id=inv.facility_id,
                    facility_name=inv.facility.facility_name,
                    medicine_id=inv.medicine_id,
                    medicine_name=inv.medicine.medicine_name,
                    medicine_category=inv.medicine.category,
                    current_usable_stock=usable_stock,
                    reserved_stock=inv.reserved_stock,
                    safety_stock=inv.safety_stock,
                    forecasted_demand_lead_time=0,
                    forecasted_demand_coverage=0,
                    target_stock=inv.safety_stock,
                    confirmed_incoming_po_qty=incoming_po_qty,
                    redistribution_incoming_qty=red_in_qty,
                    redistribution_outgoing_qty=red_out_qty,
                    projected_stock_position=projected_pos,
                    required_quantity=0,
                    recommended_order_quantity=0,
                    supplier_moq=0,
                    selected_supplier_id=None,
                    selected_supplier_name=None,
                    estimated_unit_price=None,
                    estimated_total_cost=None,
                    expected_delivery_date=None,
                    risk_level=risk_level,
                    resolution_classification=ProcurementRecommendation.ResolutionClass.INSUFFICIENT_FORECAST_DATA,
                    supplier_ranking=[],
                    explanation=expl,
                )
            )
            continue

        if inv.medicine_id not in ranked_cache:
            ranked_cache[inv.medicine_id] = rank_suppliers_for_medicine(inv.medicine_id, evidence_index)
        ranked_suppliers = ranked_cache[inv.medicine_id]
        top_sup = ranked_suppliers[0] if ranked_suppliers else None

        lead_days = top_sup['lead_time_days'] if top_sup else 7
        lt_end = reference_date + timedelta(days=max(0, lead_days - 1))
        demand_lt = int(math.ceil(sum(q for d, q in fcst_rows if d <= lt_end)))
        demand_cov = int(math.ceil(sum(q for _, q in fcst_rows)))

        target_stock = inv.safety_stock + demand_cov
        required_qty = max(0, target_stock - projected_pos)

        if required_qty == 0:
            pos_without_red = usable_stock + incoming_po_qty - red_out_qty
            if red_in_qty > 0 and pos_without_red < target_stock:
                res_class = ProcurementRecommendation.ResolutionClass.REDISTRIBUTION_SUFFICIENT
            else:
                res_class = ProcurementRecommendation.ResolutionClass.INCOMING_SUPPLY_SUFFICIENT
            rec_order_qty = 0
            sup_moq = top_sup['minimum_order_quantity'] if top_sup else 0
            unit_price = None
            total_cost = None
            exp_delivery = None
        else:
            if red_in_qty > 0:
                res_class = ProcurementRecommendation.ResolutionClass.REDISTRIBUTION_PARTIAL
            else:
                res_class = ProcurementRecommendation.ResolutionClass.REDISTRIBUTION_UNAVAILABLE

            sup_moq = top_sup['minimum_order_quantity'] if top_sup else 0
            rec_order_qty = max(required_qty, sup_moq) if top_sup else required_qty
            if top_sup and top_sup['unit_price'] is not None:
                unit_price = Decimal(f"{top_sup['unit_price']:.2f}")
                total_cost = Decimal(f"{rec_order_qty * float(unit_price):.2f}")
            else:
                unit_price = None
                total_cost = None
            exp_delivery = reference_date + timedelta(days=lead_days) if top_sup else None

        expl = _build_explanation(
            {
                'facility_name': inv.facility.facility_name,
                'facility_id': inv.facility_id,
                'medicine_name': inv.medicine.medicine_name,
                'current_usable_stock': usable_stock,
                'reserved_stock': inv.reserved_stock,
                'safety_stock': inv.safety_stock,
                'target_coverage_days': target_coverage_days,
                'target_stock': target_stock,
                'forecasted_demand_coverage': demand_cov,
                'confirmed_incoming_po_qty': incoming_po_qty,
                'redistribution_incoming_qty': red_in_qty,
                'redistribution_outgoing_qty': red_out_qty,
                'projected_stock_position': projected_pos,
                'required_quantity': required_qty,
                'recommended_order_quantity': rec_order_qty,
                'selected_supplier_id': top_sup['supplier_id'] if top_sup else None,
                'selected_supplier_name': top_sup['supplier_name'] if top_sup else None,
                'expected_delivery_date': exp_delivery,
                'resolution_classification': res_class,
            }
        )

        evaluations.append(
            RequirementEvaluation(
                facility_id=inv.facility_id,
                facility_name=inv.facility.facility_name,
                medicine_id=inv.medicine_id,
                medicine_name=inv.medicine.medicine_name,
                medicine_category=inv.medicine.category,
                current_usable_stock=usable_stock,
                reserved_stock=inv.reserved_stock,
                safety_stock=inv.safety_stock,
                forecasted_demand_lead_time=demand_lt,
                forecasted_demand_coverage=demand_cov,
                target_stock=target_stock,
                confirmed_incoming_po_qty=incoming_po_qty,
                redistribution_incoming_qty=red_in_qty,
                redistribution_outgoing_qty=red_out_qty,
                projected_stock_position=projected_pos,
                required_quantity=required_qty,
                recommended_order_quantity=rec_order_qty,
                supplier_moq=sup_moq,
                selected_supplier_id=top_sup['supplier_id'] if top_sup else None,
                selected_supplier_name=top_sup['supplier_name'] if top_sup else None,
                estimated_unit_price=unit_price,
                estimated_total_cost=total_cost,
                expected_delivery_date=exp_delivery,
                risk_level=risk_level,
                resolution_classification=res_class,
                supplier_ranking=ranked_suppliers,
                explanation=expl,
            )
        )

    return evaluations
