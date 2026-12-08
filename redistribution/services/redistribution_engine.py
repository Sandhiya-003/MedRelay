from datetime import date
from decimal import Decimal
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from inventory.models import Inventory, MedicineBatch
from redistribution.models import (
    RedistributionAuditLog,
    RedistributionProposal,
    RedistributionProposalItem,
)
from redistribution.services.matching_engine import MatchingResult, run_matching_engine


def _next_proposal_number() -> int:
    """Return the next sequential integer suffix for REDxxxxx proposal IDs."""
    max_num = 0
    for pid in RedistributionProposal.objects.values_list('proposal_id', flat=True):
        m = re.match(r'^RED(\d+)$', pid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return max_num + 1


def _next_transfer_batch_number() -> int:
    max_num = 0
    for bid in MedicineBatch.objects.filter(batch_id__startswith='BT').values_list('batch_id', flat=True):
        m = re.match(r'^BT(\d+)$', bid)
        if m:
            max_num = max(max_num, int(m.group(1)))
    return max_num + 1


def analyse_opportunities(reference_date: date) -> MatchingResult:
    """Run the matching engine in read-only analysis mode."""
    return run_matching_engine(reference_date=reference_date)


def generate_proposals(
    *,
    reference_date: date,
    dry_run: bool = False,
    actor=None,
) -> dict:
    """Persist redistribution proposals idempotently, preserving approved/completed records."""
    result = run_matching_engine(reference_date=reference_date)

    # Preserve existing non-proposed proposals (approved, dispatched, received, rejected, cancelled)
    active_keys = set(
        RedistributionProposal.objects.filter(
            status__in=[
                RedistributionProposal.Status.APPROVED,
                RedistributionProposal.Status.DISPATCHED,
            ]
        ).values_list('source_facility_id', 'destination_facility_id', 'medicine_id')
    )

    if dry_run:
        filtered_matches = [
            m
            for m in result.matches
            if (m.source_facility_id, m.destination_facility_id, m.medicine_id) not in active_keys
        ]
        return {
            'dry_run': True,
            'matching_result': result,
            'proposals_created': len(filtered_matches),
            'total_quantity': sum(m.proposed_quantity for m in filtered_matches),
        }

    created_count = 0
    total_qty = 0

    with transaction.atomic():
        # Replace only unapproved 'proposed' / 'draft' recommendations so reruns are idempotent
        RedistributionProposal.objects.filter(
            status__in=[RedistributionProposal.Status.DRAFT, RedistributionProposal.Status.PROPOSED]
        ).delete()

        next_num = _next_proposal_number()
        for match in result.matches:
            key = (match.source_facility_id, match.destination_facility_id, match.medicine_id)
            if key in active_keys:
                continue

            proposal_id = f'RED{next_num:05d}'
            next_num += 1

            proposal = RedistributionProposal.objects.create(
                proposal_id=proposal_id,
                source_facility_id=match.source_facility_id,
                destination_facility_id=match.destination_facility_id,
                medicine_id=match.medicine_id,
                route=match.route,
                reference_date=reference_date,
                donor_usable_stock=match.donor.usable_stock,
                donor_projected_demand=match.donor.projected_demand,
                donor_safety_stock=match.donor.safety_stock,
                donor_transferable_surplus=match.donor.transferable_surplus,
                recipient_available_stock=match.recipient.available_stock,
                recipient_shortage_quantity=match.recipient.shortage_quantity,
                recipient_stockout_date=match.recipient.estimated_stockout_date,
                recipient_shortage_severity=match.recipient.severity,
                proposed_quantity=match.proposed_quantity,
                estimated_transport_hours=match.route.estimated_transport_hours,
                estimated_lead_time_days=match.lead_time_days,
                estimated_arrival_date=match.estimated_arrival_date,
                estimated_transport_cost=match.route.transport_cost,
                arrives_before_stockout=match.arrives_before_stockout,
                recommendation_priority=match.recommendation_priority,
                priority_score=match.priority_score,
                explanation=match.explanation,
                status=RedistributionProposal.Status.PROPOSED,
            )

            items = [
                RedistributionProposalItem(
                    proposal=proposal,
                    source_batch=alloc.batch,
                    proposed_quantity=alloc.quantity,
                    batch_number_snapshot=alloc.batch.batch_number,
                    expiry_date_snapshot=alloc.batch.expiry_date,
                    expected_arrival_date=match.estimated_arrival_date,
                    remaining_shelf_life_days=alloc.remaining_shelf_life_days,
                )
                for alloc in match.allocations
            ]
            RedistributionProposalItem.objects.bulk_create(items)

            RedistributionAuditLog.objects.create(
                proposal=proposal,
                event_type=RedistributionAuditLog.EventType.GENERATED,
                previous_status='',
                new_status=RedistributionProposal.Status.PROPOSED,
                actor=actor,
                notes=f'Generated for {match.proposed_quantity} units via {match.route.route_id}.',
            )

            created_count += 1
            total_qty += match.proposed_quantity

    return {
        'dry_run': False,
        'matching_result': result,
        'proposals_created': created_count,
        'total_quantity': total_qty,
    }


def approve_proposal(*, proposal_id: str, actor, notes: str = '') -> RedistributionProposal:
    """Authorize a proposed redistribution without modifying inventory."""
    with transaction.atomic():
        proposal = RedistributionProposal.objects.select_for_update().get(proposal_id=proposal_id)
        if proposal.status != RedistributionProposal.Status.PROPOSED:
            raise ValidationError(f'Only proposed transfers can be approved (current status: {proposal.status}).')

        prev_status = proposal.status
        proposal.status = RedistributionProposal.Status.APPROVED
        proposal.approved_by = actor
        proposal.approved_at = timezone.now()
        proposal.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])

        RedistributionAuditLog.objects.create(
            proposal=proposal,
            event_type=RedistributionAuditLog.EventType.APPROVED,
            previous_status=prev_status,
            new_status=proposal.status,
            actor=actor,
            notes=notes or 'Proposal approved for dispatch.',
        )
        return proposal


def reject_proposal(*, proposal_id: str, actor, notes: str = '') -> RedistributionProposal:
    """Reject a proposed or approved redistribution without modifying inventory."""
    with transaction.atomic():
        proposal = RedistributionProposal.objects.select_for_update().get(proposal_id=proposal_id)
        if proposal.status not in (
            RedistributionProposal.Status.DRAFT,
            RedistributionProposal.Status.PROPOSED,
            RedistributionProposal.Status.APPROVED,
        ):
            raise ValidationError(f'Cannot reject proposal in status "{proposal.status}".')

        prev_status = proposal.status
        proposal.status = RedistributionProposal.Status.REJECTED
        proposal.save(update_fields=['status', 'updated_at'])

        RedistributionAuditLog.objects.create(
            proposal=proposal,
            event_type=RedistributionAuditLog.EventType.REJECTED,
            previous_status=prev_status,
            new_status=proposal.status,
            actor=actor,
            notes=notes or 'Proposal rejected.',
        )
        return proposal


def cancel_proposal(*, proposal_id: str, actor, notes: str = '') -> RedistributionProposal:
    """Cancel an un-dispatched proposal without modifying inventory."""
    with transaction.atomic():
        proposal = RedistributionProposal.objects.select_for_update().get(proposal_id=proposal_id)
        if proposal.status not in (
            RedistributionProposal.Status.DRAFT,
            RedistributionProposal.Status.PROPOSED,
            RedistributionProposal.Status.APPROVED,
        ):
            raise ValidationError(f'Cannot cancel proposal in status "{proposal.status}".')

        prev_status = proposal.status
        proposal.status = RedistributionProposal.Status.CANCELLED
        proposal.save(update_fields=['status', 'updated_at'])

        RedistributionAuditLog.objects.create(
            proposal=proposal,
            event_type=RedistributionAuditLog.EventType.CANCELLED,
            previous_status=prev_status,
            new_status=proposal.status,
            actor=actor,
            notes=notes or 'Proposal cancelled.',
        )
        return proposal


def dispatch_proposal(*, proposal_id: str, actor, notes: str = '') -> RedistributionProposal:
    """Atomically deduct allocated batch quantities and source inventory on dispatch."""
    with transaction.atomic():
        proposal = RedistributionProposal.objects.select_for_update().get(proposal_id=proposal_id)
        if proposal.status != RedistributionProposal.Status.APPROVED:
            raise ValidationError(
                f'Only approved proposals can be dispatched (current status: {proposal.status}).'
            )

        items = list(
            RedistributionProposalItem.objects.select_for_update()
            .filter(proposal=proposal)
            .order_by('id')
        )
        if not items or sum(i.proposed_quantity for i in items) != proposal.proposed_quantity:
            raise ValidationError('Batch allocation items do not match proposal quantity.')

        source_inv = Inventory.objects.select_for_update().get(
            facility_id=proposal.source_facility_id,
            medicine_id=proposal.medicine_id,
        )
        if source_inv.available_stock < proposal.proposed_quantity:
            raise ValidationError(
                f'Insufficient usable stock at {proposal.source_facility_id}: '
                f'available {source_inv.available_stock}, required {proposal.proposed_quantity}.'
            )

        batch_ids = [item.source_batch_id for item in items]
        locked_batches = {
            b.batch_id: b
            for b in MedicineBatch.objects.select_for_update().filter(batch_id__in=batch_ids)
        }

        for item in items:
            batch = locked_batches[item.source_batch_id]
            if batch.batch_status != MedicineBatch.BatchStatus.ACTIVE:
                raise ValidationError(f'Batch {batch.batch_number} is no longer active ({batch.batch_status}).')
            if batch.expiry_date < proposal.reference_date:
                raise ValidationError(f'Batch {batch.batch_number} is expired ({batch.expiry_date}).')
            if batch.quantity_remaining < item.proposed_quantity:
                raise ValidationError(
                    f'Batch {batch.batch_number} has only {batch.quantity_remaining} units remaining.'
                )
            batch.quantity_remaining -= item.proposed_quantity
            if batch.quantity_remaining == 0:
                batch.batch_status = MedicineBatch.BatchStatus.DEPLETED
            batch.save(update_fields=['quantity_remaining', 'batch_status'])

        source_inv.current_stock -= proposal.proposed_quantity
        source_inv.last_updated = proposal.reference_date
        source_inv.save(update_fields=['current_stock', 'last_updated'])

        prev_status = proposal.status
        proposal.status = RedistributionProposal.Status.DISPATCHED
        proposal.dispatched_by = actor
        proposal.dispatched_at = timezone.now()
        proposal.save(update_fields=['status', 'dispatched_by', 'dispatched_at', 'updated_at'])

        RedistributionAuditLog.objects.create(
            proposal=proposal,
            event_type=RedistributionAuditLog.EventType.DISPATCHED,
            previous_status=prev_status,
            new_status=proposal.status,
            actor=actor,
            notes=notes or f'Dispatched {proposal.proposed_quantity} units from {proposal.source_facility_id}.',
        )
        return proposal


def receive_proposal(*, proposal_id: str, actor, notes: str = '') -> RedistributionProposal:
    """Atomically credit destination inventory and create destination batch records on receipt."""
    with transaction.atomic():
        proposal = RedistributionProposal.objects.select_for_update().get(proposal_id=proposal_id)
        if proposal.status != RedistributionProposal.Status.DISPATCHED:
            raise ValidationError(
                f'Only dispatched transfers can be received (current status: {proposal.status}).'
            )

        items = list(
            RedistributionProposalItem.objects.select_for_update()
            .select_related('source_batch')
            .filter(proposal=proposal)
            .order_by('id')
        )
        if not items or sum(i.proposed_quantity for i in items) != proposal.proposed_quantity:
            raise ValidationError('Dispatched batch items do not match proposal quantity.')

        dest_inv = Inventory.objects.select_for_update().get(
            facility_id=proposal.destination_facility_id,
            medicine_id=proposal.medicine_id,
        )

        next_bt_num = _next_transfer_batch_number()
        for idx, item in enumerate(items, start=1):
            src_batch = item.source_batch
            bt_id = f'BT{next_bt_num:05d}'
            next_bt_num += 1
            dest_batch = MedicineBatch.objects.create(
                batch_id=bt_id,
                facility_id=proposal.destination_facility_id,
                medicine_id=proposal.medicine_id,
                batch_number=f'TR-{proposal.proposal_id}-{idx}',
                quantity_received=item.proposed_quantity,
                quantity_remaining=item.proposed_quantity,
                manufacturing_date=src_batch.manufacturing_date,
                expiry_date=src_batch.expiry_date,
                received_date=proposal.estimated_arrival_date,
                supplier=src_batch.supplier,
                unit_cost=src_batch.unit_cost,
                batch_status=MedicineBatch.BatchStatus.ACTIVE,
                quarantine_reason='',
                purchase_order=src_batch.purchase_order,
            )
            item.destination_batch = dest_batch
            item.save(update_fields=['destination_batch'])

        dest_inv.current_stock += proposal.proposed_quantity
        dest_inv.last_updated = proposal.estimated_arrival_date
        dest_inv.save(update_fields=['current_stock', 'last_updated'])

        prev_status = proposal.status
        proposal.status = RedistributionProposal.Status.RECEIVED
        proposal.received_by = actor
        proposal.received_at = timezone.now()
        proposal.save(update_fields=['status', 'received_by', 'received_at', 'updated_at'])

        RedistributionAuditLog.objects.create(
            proposal=proposal,
            event_type=RedistributionAuditLog.EventType.RECEIVED,
            previous_status=prev_status,
            new_status=proposal.status,
            actor=actor,
            notes=notes or f'Received {proposal.proposed_quantity} units at {proposal.destination_facility_id}.',
        )
        return proposal
