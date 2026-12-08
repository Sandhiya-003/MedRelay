from datetime import date, timedelta

from django.db.models import Count, F, Q, Sum

from facilities.models import Facility
from forecasting.models import ForecastResult, StockoutPrediction
from inventory.models import Inventory, MedicineBatch
from medicines.models import Medicine
from procurement.models import ProcurementRecommendation, PurchaseOrder
from redistribution.models import RedistributionProposal


def build_stockout_context(
    *,
    facility_id: str,
    medicine_id: str,
    reference_date: date,
) -> tuple[dict, dict]:
    """Build grounded context and source_references for a StockoutPrediction."""
    pred = StockoutPrediction.objects.select_related('facility', 'medicine').get(
        facility_id=facility_id,
        medicine_id=medicine_id,
    )

    fcst_qs = ForecastResult.objects.filter(
        facility_id=facility_id,
        medicine_id=medicine_id,
        forecast_date__gte=reference_date,
    ).order_by('forecast_date')
    fcst_dates = list(fcst_qs.values_list('forecast_date', flat=True))
    fcst_range = f'{fcst_dates[0].isoformat()}..{fcst_dates[-1].isoformat()}' if fcst_dates else 'none'

    open_pos = list(
        PurchaseOrder.objects.filter(
            facility_id=facility_id,
            medicine_id=medicine_id,
            order_status__in=[
                PurchaseOrder.OrderStatus.PENDING,
                PurchaseOrder.OrderStatus.DELAYED,
                PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
            ],
            expected_delivery_date__gte=reference_date,
        )
        .values('purchase_order_id', 'expected_delivery_date', 'ordered_quantity', 'received_quantity', 'order_status')
        .order_by('expected_delivery_date')[:5]
    )

    eligible_proposals = list(
        RedistributionProposal.objects.filter(
            destination_facility_id=facility_id,
            medicine_id=medicine_id,
            status__in=[
                RedistributionProposal.Status.PROPOSED,
                RedistributionProposal.Status.APPROVED,
                RedistributionProposal.Status.DISPATCHED,
            ],
        )
        .values('proposal_id', 'source_facility_id', 'proposed_quantity', 'estimated_arrival_date', 'status')[:5]
    )

    proc_recs = list(
        ProcurementRecommendation.objects.filter(
            facility_id=facility_id,
            medicine_id=medicine_id,
            status__in=[
                ProcurementRecommendation.Status.PROPOSED,
                ProcurementRecommendation.Status.APPROVED,
            ],
        ).values('recommendation_id', 'recommended_order_quantity', 'selected_supplier_id', 'expected_delivery_date', 'status')[:3]
    )

    context = {
        'reference_date': reference_date.isoformat(),
        'facility_id': pred.facility_id,
        'facility_name': pred.facility.facility_name,
        'medicine_id': pred.medicine_id,
        'medicine_name': pred.medicine.medicine_name,
        'current_stock': pred.current_stock,
        'reserved_stock': pred.reserved_stock,
        'available_usable_stock': pred.available_stock,
        'safety_stock': pred.safety_stock,
        'reorder_level': pred.reorder_level,
        'avg_predicted_daily_demand': str(pred.avg_predicted_daily_demand),
        'estimated_stockout_date': pred.estimated_stockout_date.isoformat() if pred.estimated_stockout_date else None,
        'days_until_stockout': pred.days_until_stockout,
        'safety_breach_date': pred.safety_breach_date.isoformat() if pred.safety_breach_date else None,
        'risk_level': pred.risk_level,
        'incoming_po_before_stockout': pred.incoming_po_before_stockout,
        'confirmed_incoming_pos': [
            {
                'purchase_order_id': p['purchase_order_id'],
                'expected_delivery_date': p['expected_delivery_date'].isoformat(),
                'outstanding_qty': max(0, int(p['ordered_quantity']) - int(p['received_quantity'])),
                'status': p['order_status'],
            }
            for p in open_pos
        ],
        'redistribution_proposals': [
            {
                'proposal_id': r['proposal_id'],
                'source_facility_id': r['source_facility_id'],
                'proposed_quantity': r['proposed_quantity'],
                'estimated_arrival_date': r['estimated_arrival_date'].isoformat(),
                'status': r['status'],
            }
            for r in eligible_proposals
        ],
        'procurement_recommendations': [
            {
                'recommendation_id': pr['recommendation_id'],
                'recommended_order_quantity': pr['recommended_order_quantity'],
                'selected_supplier_id': pr['selected_supplier_id'],
                'expected_delivery_date': pr['expected_delivery_date'].isoformat() if pr['expected_delivery_date'] else None,
                'status': pr['status'],
            }
            for pr in proc_recs
        ],
    }

    source_refs = {
        'stockout_prediction_id': pred.id,
        'forecast_date_range': fcst_range,
        'purchase_order_ids': [p['purchase_order_id'] for p in open_pos],
        'redistribution_proposal_ids': [r['proposal_id'] for r in eligible_proposals],
        'procurement_recommendation_ids': [pr['recommendation_id'] for pr in proc_recs],
    }
    return context, source_refs


def build_redistribution_context(*, proposal_id: str) -> tuple[dict, dict]:
    """Build grounded context and source_references for a RedistributionProposal."""
    prop = RedistributionProposal.objects.select_related(
        'source_facility',
        'destination_facility',
        'medicine',
        'route',
    ).get(proposal_id=proposal_id)

    items = list(
        prop.items.select_related('source_batch')
        .order_by('expiry_date_snapshot')
        .values(
            'source_batch_id',
            'batch_number_snapshot',
            'proposed_quantity',
            'expiry_date_snapshot',
            'remaining_shelf_life_days',
        )
    )
    remaining_donor_after = max(0, prop.donor_usable_stock - prop.proposed_quantity)
    unresolved_shortage = max(0, prop.recipient_shortage_quantity - prop.proposed_quantity)

    context = {
        'reference_date': prop.reference_date.isoformat(),
        'proposal_id': prop.proposal_id,
        'status': prop.status,
        'source_facility_id': prop.source_facility_id,
        'source_facility_name': prop.source_facility.facility_name,
        'destination_facility_id': prop.destination_facility_id,
        'destination_facility_name': prop.destination_facility.facility_name,
        'medicine_id': prop.medicine_id,
        'medicine_name': prop.medicine.medicine_name,
        'donor_usable_stock': prop.donor_usable_stock,
        'donor_projected_demand': prop.donor_projected_demand,
        'donor_safety_stock': prop.donor_safety_stock,
        'donor_transferable_surplus': prop.donor_transferable_surplus,
        'remaining_donor_stock_after_transfer': remaining_donor_after,
        'recipient_available_stock': prop.recipient_available_stock,
        'recipient_shortage_quantity': prop.recipient_shortage_quantity,
        'recipient_stockout_date': prop.recipient_stockout_date.isoformat() if prop.recipient_stockout_date else None,
        'proposed_quantity': prop.proposed_quantity,
        'unresolved_shortage_after_transfer': unresolved_shortage,
        'estimated_lead_time_days': prop.estimated_lead_time_days,
        'estimated_transport_hours': str(prop.estimated_transport_hours) if prop.estimated_transport_hours else None,
        'estimated_arrival_date': prop.estimated_arrival_date.isoformat(),
        'arrives_before_stockout': prop.arrives_before_stockout,
        'fefo_allocated_batches': [
            {
                'batch_id': i['source_batch_id'],
                'batch_number': i['batch_number_snapshot'],
                'quantity': i['proposed_quantity'],
                'expiry_date': i['expiry_date_snapshot'].isoformat(),
                'remaining_shelf_life_at_arrival_days': i['remaining_shelf_life_days'],
            }
            for i in items
        ],
    }

    source_refs = {
        'proposal_id': prop.proposal_id,
        'route_id': prop.route_id,
        'source_batch_ids': [i['source_batch_id'] for i in items],
    }
    return context, source_refs


def build_procurement_context(*, recommendation_id: str) -> tuple[dict, dict]:
    """Build grounded context and source_references for a ProcurementRecommendation."""
    rec = ProcurementRecommendation.objects.select_related(
        'facility',
        'medicine',
        'selected_supplier',
    ).get(recommendation_id=recommendation_id)

    moq_excess = max(0, rec.recommended_order_quantity - rec.required_quantity)
    open_po_ids = list(
        PurchaseOrder.objects.filter(
            facility_id=rec.facility_id,
            medicine_id=rec.medicine_id,
            order_status__in=[
                PurchaseOrder.OrderStatus.PENDING,
                PurchaseOrder.OrderStatus.DELAYED,
                PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
            ],
            expected_delivery_date__gte=rec.reference_date,
        ).values_list('purchase_order_id', flat=True)[:5]
    )

    context = {
        'reference_date': rec.reference_date.isoformat(),
        'recommendation_id': rec.recommendation_id,
        'status': rec.status,
        'facility_id': rec.facility_id,
        'facility_name': rec.facility.facility_name,
        'medicine_id': rec.medicine_id,
        'medicine_name': rec.medicine.medicine_name,
        'current_usable_stock': rec.current_usable_stock,
        'reserved_stock': rec.reserved_stock,
        'safety_stock': rec.safety_stock,
        'target_coverage_days': rec.target_coverage_days,
        'forecasted_demand_coverage': rec.forecasted_demand_coverage,
        'target_stock': rec.target_stock,
        'confirmed_incoming_po_qty': rec.confirmed_incoming_po_qty,
        'redistribution_incoming_qty': rec.redistribution_incoming_qty,
        'redistribution_outgoing_qty': rec.redistribution_outgoing_qty,
        'projected_stock_position': rec.projected_stock_position,
        'required_quantity': rec.required_quantity,
        'supplier_moq': rec.supplier_moq,
        'recommended_order_quantity': rec.recommended_order_quantity,
        'moq_excess_quantity': moq_excess,
        'selected_supplier_id': rec.selected_supplier_id,
        'selected_supplier_name': rec.selected_supplier.supplier_name if rec.selected_supplier else None,
        'estimated_unit_price': str(rec.estimated_unit_price) if rec.estimated_unit_price is not None else None,
        'estimated_total_cost': str(rec.estimated_total_cost) if rec.estimated_total_cost is not None else None,
        'expected_delivery_date': rec.expected_delivery_date.isoformat() if rec.expected_delivery_date else None,
        'risk_level': rec.risk_level,
        'resolution_classification': rec.resolution_classification,
        'supplier_comparison': rec.supplier_ranking_json[:4],
    }

    source_refs = {
        'recommendation_id': rec.recommendation_id,
        'selected_supplier_id': rec.selected_supplier_id,
        'open_purchase_order_ids': open_po_ids,
    }
    return context, source_refs


def build_daily_summary_context(*, reference_date: date, authorized_facility_ids: set[str] | None = None) -> tuple[dict, dict]:
    """Build grounded network-wide (or facility-scoped) daily supply summary metrics."""
    fac_filter = {}
    red_filter = {}
    if authorized_facility_ids is not None:
        fac_filter = {'facility_id__in': authorized_facility_ids}
        red_filter = {'destination_facility_id__in': authorized_facility_ids}

    total_facilities = Facility.objects.filter(**fac_filter).count() if authorized_facility_ids is not None else Facility.objects.count()
    total_medicines = Medicine.objects.count()

    pred_qs = StockoutPrediction.objects.filter(**fac_filter)
    pred_agg = pred_qs.aggregate(
        critical=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.CRITICAL)),
        high=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.HIGH)),
    )

    d30 = reference_date + timedelta(days=30)
    expiring_meds = (
        MedicineBatch.objects.filter(
            batch_status=MedicineBatch.BatchStatus.ACTIVE,
            expiry_date__gte=reference_date,
            expiry_date__lte=d30,
            **fac_filter,
        )
        .values('medicine_id')
        .distinct()
        .count()
    )

    open_red_qs = RedistributionProposal.objects.filter(
        status__in=[RedistributionProposal.Status.PROPOSED, RedistributionProposal.Status.APPROVED],
        **red_filter,
    )
    open_red_count = open_red_qs.count()
    covered_pairs = set(open_red_qs.values_list('destination_facility_id', 'medicine_id'))
    critical_pairs = list(
        pred_qs.filter(risk_level=StockoutPrediction.RiskLevel.CRITICAL).values_list('facility_id', 'medicine_id')
    )
    unresolved_shortages = sum(1 for p in critical_pairs if p not in covered_pairs)

    proc_awaiting = ProcurementRecommendation.objects.filter(
        status=ProcurementRecommendation.Status.PROPOSED,
        **fac_filter,
    ).count()

    open_pos = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ],
        **fac_filter,
    ).count()

    context = {
        'reference_date': reference_date.isoformat(),
        'total_facilities': total_facilities,
        'total_medicines': total_medicines,
        'critical_stockout_alerts': pred_agg['critical'] or 0,
        'high_risk_stockout_alerts': pred_agg['high'] or 0,
        'medicines_nearing_expiry_30d': expiring_meds,
        'open_redistribution_proposals': open_red_count,
        'unresolved_critical_shortages': unresolved_shortages,
        'procurement_awaiting_approval': proc_awaiting,
        'outstanding_purchase_orders': open_pos,
    }
    source_refs = {
        'reference_date': reference_date.isoformat(),
        'scope': 'authorized_facilities' if authorized_facility_ids is not None else 'network',
    }
    return context, source_refs
