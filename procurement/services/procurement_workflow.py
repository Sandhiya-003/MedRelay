from datetime import date
from decimal import Decimal
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from procurement.models import (
    ProcurementAuditLog,
    ProcurementRecommendation,
    PurchaseOrder,
)
from procurement.services.requirement_engine import evaluate_facility_medicine_requirements


def _next_recommendation_number() -> int:
    max_num = 0
    for rid in ProcurementRecommendation.objects.values_list('recommendation_id', flat=True):
        m = re.match(r'^PRC(\d+)$', rid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return max_num + 1


def _next_po_number() -> int:
    max_num = 0
    for poid in PurchaseOrder.objects.values_list('purchase_order_id', flat=True):
        m = re.match(r'^PO(\d+)$', poid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return max_num + 1


def analyse_requirements(*, reference_date: date, target_coverage_days: int = 30) -> dict:
    """Run read-only procurement requirement analysis across all facility-medicine pairs."""
    evals = evaluate_facility_medicine_requirements(
        reference_date=reference_date,
        target_coverage_days=target_coverage_days,
    )
    by_class = {}
    actionable = []
    for ev in evals:
        by_class[ev.resolution_classification] = by_class.get(ev.resolution_classification, 0) + 1
        if ev.required_quantity > 0 or (
            ev.resolution_classification == ProcurementRecommendation.ResolutionClass.INSUFFICIENT_FORECAST_DATA
        ):
            actionable.append(ev)

    return {
        'total_evaluated': len(evals),
        'by_classification': by_class,
        'actionable': actionable,
        'total_recommended_qty': sum(e.recommended_order_quantity for e in actionable),
        'total_estimated_cost': sum(
            float(e.estimated_total_cost) for e in actionable if e.estimated_total_cost is not None
        ),
    }


def generate_recommendations(
    *,
    reference_date: date,
    target_coverage_days: int = 30,
    dry_run: bool = False,
    actor=None,
) -> dict:
    """Generate idempotent procurement recommendations without auto-creating purchase orders."""
    analysis = analyse_requirements(
        reference_date=reference_date,
        target_coverage_days=target_coverage_days,
    )
    actionable = analysis['actionable']

    # Preserve existing approved or PO-created recommendations for the same (facility, medicine)
    protected_keys = set(
        ProcurementRecommendation.objects.filter(
            status__in=[
                ProcurementRecommendation.Status.APPROVED,
                ProcurementRecommendation.Status.PO_CREATED,
            ]
        ).values_list('facility_id', 'medicine_id')
    )

    to_create = [e for e in actionable if (e.facility_id, e.medicine_id) not in protected_keys]

    if dry_run:
        return {
            'dry_run': True,
            'analysis': analysis,
            'recommendations_created': len(to_create),
            'total_recommended_qty': sum(e.recommended_order_quantity for e in to_create),
        }

    created_count = 0
    total_qty = 0
    with transaction.atomic():
        # Replace only unapproved 'proposed'/'draft' recommendations so reruns are idempotent
        ProcurementRecommendation.objects.filter(
            status__in=[
                ProcurementRecommendation.Status.DRAFT,
                ProcurementRecommendation.Status.PROPOSED,
            ]
        ).delete()

        next_num = _next_recommendation_number()
        for ev in to_create:
            rec_id = f'PRC{next_num:05d}'
            next_num += 1
            rec = ProcurementRecommendation.objects.create(
                recommendation_id=rec_id,
                facility_id=ev.facility_id,
                medicine_id=ev.medicine_id,
                selected_supplier_id=ev.selected_supplier_id,
                reference_date=reference_date,
                target_coverage_days=target_coverage_days,
                current_usable_stock=ev.current_usable_stock,
                reserved_stock=ev.reserved_stock,
                safety_stock=ev.safety_stock,
                forecasted_demand_lead_time=ev.forecasted_demand_lead_time,
                forecasted_demand_coverage=ev.forecasted_demand_coverage,
                target_stock=ev.target_stock,
                confirmed_incoming_po_qty=ev.confirmed_incoming_po_qty,
                redistribution_incoming_qty=ev.redistribution_incoming_qty,
                redistribution_outgoing_qty=ev.redistribution_outgoing_qty,
                projected_stock_position=ev.projected_stock_position,
                required_quantity=ev.required_quantity,
                supplier_moq=ev.supplier_moq,
                recommended_order_quantity=ev.recommended_order_quantity,
                estimated_unit_price=ev.estimated_unit_price,
                estimated_total_cost=ev.estimated_total_cost,
                expected_delivery_date=ev.expected_delivery_date,
                risk_level=ev.risk_level,
                resolution_classification=ev.resolution_classification,
                supplier_ranking_json=ev.supplier_ranking,
                explanation=ev.explanation,
                status=ProcurementRecommendation.Status.PROPOSED,
            )
            ProcurementAuditLog.objects.create(
                recommendation=rec,
                event_type=ProcurementAuditLog.EventType.GENERATED,
                previous_status='',
                new_status=ProcurementRecommendation.Status.PROPOSED,
                actor=actor,
                notes=f'Generated for {ev.recommended_order_quantity} units ({ev.resolution_classification}).',
            )
            created_count += 1
            total_qty += ev.recommended_order_quantity

    return {
        'dry_run': False,
        'analysis': analysis,
        'recommendations_created': created_count,
        'total_recommended_qty': total_qty,
    }


def approve_recommendation(*, recommendation_id: str, actor, notes: str = '') -> ProcurementRecommendation:
    """Approve a proposed procurement recommendation without creating a PO."""
    with transaction.atomic():
        rec = ProcurementRecommendation.objects.select_for_update().get(recommendation_id=recommendation_id)
        if rec.status != ProcurementRecommendation.Status.PROPOSED:
            raise ValidationError(
                f'Only proposed recommendations can be approved (current status: {rec.status}).'
            )
        prev = rec.status
        now = timezone.now()
        rec.status = ProcurementRecommendation.Status.APPROVED
        rec.reviewed_by = actor
        rec.reviewed_at = now
        rec.approved_by = actor
        rec.approved_at = now
        rec.save(
            update_fields=[
                'status',
                'reviewed_by',
                'reviewed_at',
                'approved_by',
                'approved_at',
                'updated_at',
            ]
        )
        ProcurementAuditLog.objects.create(
            recommendation=rec,
            event_type=ProcurementAuditLog.EventType.APPROVED,
            previous_status=prev,
            new_status=rec.status,
            actor=actor,
            notes=notes or 'Procurement recommendation approved.',
        )
        return rec


def reject_recommendation(*, recommendation_id: str, actor, notes: str = '') -> ProcurementRecommendation:
    """Reject a proposed or approved recommendation."""
    with transaction.atomic():
        rec = ProcurementRecommendation.objects.select_for_update().get(recommendation_id=recommendation_id)
        if rec.status not in (
            ProcurementRecommendation.Status.DRAFT,
            ProcurementRecommendation.Status.PROPOSED,
            ProcurementRecommendation.Status.APPROVED,
        ):
            raise ValidationError(f'Cannot reject recommendation in status "{rec.status}".')
        prev = rec.status
        rec.status = ProcurementRecommendation.Status.REJECTED
        rec.reviewed_by = actor
        rec.reviewed_at = timezone.now()
        rec.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'updated_at'])
        ProcurementAuditLog.objects.create(
            recommendation=rec,
            event_type=ProcurementAuditLog.EventType.REJECTED,
            previous_status=prev,
            new_status=rec.status,
            actor=actor,
            notes=notes or 'Procurement recommendation rejected.',
        )
        return rec


def cancel_recommendation(*, recommendation_id: str, actor, notes: str = '') -> ProcurementRecommendation:
    """Cancel an un-converted recommendation."""
    with transaction.atomic():
        rec = ProcurementRecommendation.objects.select_for_update().get(recommendation_id=recommendation_id)
        if rec.status not in (
            ProcurementRecommendation.Status.DRAFT,
            ProcurementRecommendation.Status.PROPOSED,
            ProcurementRecommendation.Status.APPROVED,
        ):
            raise ValidationError(f'Cannot cancel recommendation in status "{rec.status}".')
        prev = rec.status
        rec.status = ProcurementRecommendation.Status.CANCELLED
        rec.save(update_fields=['status', 'updated_at'])
        ProcurementAuditLog.objects.create(
            recommendation=rec,
            event_type=ProcurementAuditLog.EventType.CANCELLED,
            previous_status=prev,
            new_status=rec.status,
            actor=actor,
            notes=notes or 'Procurement recommendation cancelled.',
        )
        return rec


def convert_to_purchase_order(*, recommendation_id: str, actor, notes: str = '') -> PurchaseOrder:
    """Revalidate live stock/supply and convert an approved recommendation into a PurchaseOrder."""
    revalidation_failed = False
    with transaction.atomic():
        rec = ProcurementRecommendation.objects.select_for_update().get(recommendation_id=recommendation_id)
        if rec.status != ProcurementRecommendation.Status.APPROVED:
            raise ValidationError(
                f'Only approved recommendations can create purchase orders (current status: {rec.status}).'
            )
        if hasattr(rec, 'generated_purchase_order'):
            raise ValidationError(
                f'Purchase order {rec.generated_purchase_order.purchase_order_id} already exists for {rec.recommendation_id}.'
            )
        if rec.selected_supplier is None:
            raise ValidationError('Cannot create a purchase order without a selected eligible supplier.')

        # Revalidate live stock position and incoming supply before PO creation
        live_evals = evaluate_facility_medicine_requirements(
            reference_date=rec.reference_date,
            target_coverage_days=rec.target_coverage_days,
            facility_id=rec.facility_id,
            medicine_id=rec.medicine_id,
        )
        if live_evals and live_evals[0].required_quantity == 0:
            revalidation_failed = True
        else:
            po_num = _next_po_number()
            po_id = f'PO{po_num:05d}'
            unit_price = rec.estimated_unit_price if rec.estimated_unit_price is not None else Decimal('0.00')
            exp_delivery = rec.expected_delivery_date or rec.reference_date

            po = PurchaseOrder.objects.create(
                purchase_order_id=po_id,
                facility=rec.facility,
                supplier=rec.selected_supplier,
                medicine=rec.medicine,
                source_recommendation=rec,
                order_date=rec.reference_date,
                ordered_quantity=rec.recommended_order_quantity,
                received_quantity=0,
                expected_delivery_date=exp_delivery,
                actual_delivery_date=None,
                order_status=PurchaseOrder.OrderStatus.PENDING,
                unit_price=unit_price,
                delay_days=0,
            )

            prev = rec.status
            rec.status = ProcurementRecommendation.Status.PO_CREATED
            rec.save(update_fields=['status', 'updated_at'])

            ProcurementAuditLog.objects.create(
                recommendation=rec,
                event_type=ProcurementAuditLog.EventType.PO_CREATED,
                previous_status=prev,
                new_status=rec.status,
                actor=actor,
                notes=notes or f'Created Purchase Order {po.purchase_order_id} for {po.ordered_quantity} units.',
            )
            return po

    if revalidation_failed:
        ProcurementAuditLog.objects.create(
            recommendation_id=recommendation_id,
            event_type=ProcurementAuditLog.EventType.REVALIDATION_WARNING,
            previous_status=ProcurementRecommendation.Status.APPROVED,
            new_status=ProcurementRecommendation.Status.APPROVED,
            actor=actor,
            notes='Shortage resolved during pre-PO revalidation; order creation blocked pending fresh review.',
        )
        raise ValidationError(
            'Revalidation warning: the shortage for this facility-medicine pair has already been resolved '
            'by updated stock, incoming POs, or redistribution. Please review or cancel this recommendation.'
        )
