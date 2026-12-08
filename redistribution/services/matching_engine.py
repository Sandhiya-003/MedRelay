from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
import math

from inventory.models import MedicineBatch
from medicines.models import Medicine
from redistribution.models import RedistributionProposal, TransportRoute
from redistribution.services.batch_allocation import BatchAllocationLine, allocate_fefo_batches
from redistribution.services.donor_analysis import (
    DonorCandidate,
    get_approved_batch_commitments,
    get_donor_candidates,
)
from redistribution.services.recipient_analysis import RecipientCandidate, get_recipient_candidates
from redistribution.services.redistribution_explanations import build_redistribution_explanation

SEVERITY_RANK = {
    'Critical': 4,
    'High': 3,
    'Medium': 2,
    'Low': 1,
}


@dataclass
class ProposedMatch:
    source_facility_id: str
    destination_facility_id: str
    medicine_id: str
    route: TransportRoute
    donor: DonorCandidate
    recipient: RecipientCandidate
    proposed_quantity: int
    lead_time_days: int
    estimated_arrival_date: date
    arrives_before_stockout: bool
    recommendation_priority: str
    priority_score: Decimal
    allocations: list[BatchAllocationLine]
    explanation: str


@dataclass
class MatchingResult:
    donors_count: int
    recipients_count: int
    shortage_medicines_count: int
    matches: list[ProposedMatch]
    rejected_expiry: int
    rejected_insufficient_surplus: int
    rejected_route: int
    unresolved_critical_count: int


def _medicine_compatible(med_a: Medicine, med_b: Medicine) -> bool:
    """Enforce exact medicine compatibility (identity, generic, strength, form, unit)."""
    return (
        med_a.medicine_id == med_b.medicine_id
        and med_a.generic_name == med_b.generic_name
        and med_a.strength == med_b.strength
        and med_a.dosage_form == med_b.dosage_form
        and med_a.unit_of_measure == med_b.unit_of_measure
    )


def run_matching_engine(
    *,
    reference_date: date,
    prep_days: int = 1,
    protection_days: int = 7,
    target_coverage_days: int = 14,
    min_shelf_life_days: int = 14,
) -> MatchingResult:
    """Match safe donor surpluses with projected recipient shortages using FEFO batches and routes.

    Maintains a strict temporary allocation ledger (`donor_ledger` and `batch_ledger`) so
    the same donor surplus and batch quantities are never allocated more than once.
    """
    donors = get_donor_candidates(
        reference_date=reference_date,
        prep_days=prep_days,
        protection_days=protection_days,
    )
    recipients = get_recipient_candidates(
        reference_date=reference_date,
        target_coverage_days=target_coverage_days,
    )

    # Group donors by medicine_id
    donors_by_med: dict[str, list[DonorCandidate]] = defaultdict(list)
    donor_ledger: dict[tuple[str, str], int] = {}
    for key, donor in donors.items():
        donors_by_med[donor.medicine_id].append(donor)
        donor_ledger[key] = donor.transferable_surplus

    # Load active unexpired batches for all donor pairs and initialize batch_ledger
    donor_fac_ids = {d.facility_id for d in donors.values()}
    donor_med_ids = {d.medicine_id for d in donors.values()}
    approved_batch_commits = get_approved_batch_commitments()

    batches_by_pair: dict[tuple[str, str], list[MedicineBatch]] = defaultdict(list)
    batch_ledger: dict[str, int] = {}
    if donor_fac_ids and donor_med_ids:
        active_batches = MedicineBatch.objects.filter(
            facility_id__in=donor_fac_ids,
            medicine_id__in=donor_med_ids,
            batch_status=MedicineBatch.BatchStatus.ACTIVE,
            expiry_date__gte=reference_date,
            quantity_remaining__gt=0,
        ).order_by('expiry_date', 'batch_id')
        for b in active_batches:
            committed = approved_batch_commits.get(b.batch_id, 0)
            avail_in_batch = max(0, b.quantity_remaining - committed)
            if avail_in_batch > 0:
                batches_by_pair[(b.facility_id, b.medicine_id)].append(b)
                batch_ledger[b.batch_id] = avail_in_batch

    # Load all non-suspended transport routes
    routes_map: dict[tuple[str, str], TransportRoute] = {}
    for route in TransportRoute.objects.exclude(route_status=TransportRoute.RouteStatus.SUSPENDED):
        routes_map[(route.source_facility_id, route.destination_facility_id)] = route

    medicines_map = {m.medicine_id: m for m in Medicine.objects.all()}

    # Sort recipients: highest severity, earliest stockout, largest shortage
    ordered_recipients = sorted(
        recipients,
        key=lambda r: (
            -SEVERITY_RANK.get(r.severity, 1),
            r.days_until_stockout if r.days_until_stockout is not None else 9999,
            -r.shortage_quantity,
            r.facility_id,
            r.medicine_id,
        ),
    )

    matches: list[ProposedMatch] = []
    rejected_expiry = 0
    rejected_insufficient_surplus = 0
    rejected_route = 0
    unresolved_critical = 0

    for rec in ordered_recipients:
        med_obj = medicines_map.get(rec.medicine_id)
        if not med_obj:
            continue

        remaining_need = rec.shortage_quantity
        candidate_donors = donors_by_med.get(rec.medicine_id, [])

        # Evaluate and rank feasible donor options for this recipient
        scored_options = []
        for donor in candidate_donors:
            if donor.facility_id == rec.facility_id:
                continue
            if not _medicine_compatible(med_obj, medicines_map[donor.medicine_id]):
                continue

            donor_avail_surplus = donor_ledger.get((donor.facility_id, donor.medicine_id), 0)
            if donor_avail_surplus <= 0:
                rejected_insufficient_surplus += 1
                continue

            route = routes_map.get((donor.facility_id, rec.facility_id))
            if route is None or route.estimated_transport_hours is None:
                rejected_route += 1
                continue

            lead_days = prep_days + max(1, int(math.ceil(float(route.estimated_transport_hours) / 24.0)))
            arrival_date = reference_date + timedelta(days=lead_days)
            arrives_before = (
                True
                if rec.estimated_stockout_date is None
                else (arrival_date <= rec.estimated_stockout_date)
            )
            status_penalty = 0 if route.route_status == TransportRoute.RouteStatus.ACTIVE else 1
            scored_options.append(
                (
                    0 if arrives_before else 1,
                    status_penalty,
                    lead_days,
                    float(route.transport_cost),
                    -donor_avail_surplus,
                    donor,
                    route,
                    lead_days,
                    arrival_date,
                    arrives_before,
                )
            )

        scored_options.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4]))

        allocated_for_recipient = 0
        for opt in scored_options:
            if remaining_need <= 0:
                break
            _, _, _, _, _, donor, route, lead_days, arrival_date, arrives_before = opt
            donor_key = (donor.facility_id, donor.medicine_id)
            donor_avail_surplus = donor_ledger.get(donor_key, 0)
            if donor_avail_surplus <= 0:
                continue

            target_qty = min(remaining_need, donor_avail_surplus)
            allocs, total_alloc, exp_rej = allocate_fefo_batches(
                candidate_batches=batches_by_pair.get(donor_key, []),
                batch_ledger=batch_ledger,
                quantity_needed=target_qty,
                reference_date=reference_date,
                arrival_date=arrival_date,
                min_shelf_life_days=min_shelf_life_days,
            )
            rejected_expiry += exp_rej

            if total_alloc <= 0:
                continue

            # Deduct from donor ledger to prevent double allocation
            donor_ledger[donor_key] = donor_avail_surplus - total_alloc
            remaining_need -= total_alloc
            allocated_for_recipient += total_alloc

            prio_base = SEVERITY_RANK.get(rec.severity, 1) * 25.0
            timeliness_bonus = 15.0 if arrives_before else 0.0
            lead_penalty = min(10.0, float(lead_days))
            score = Decimal(f'{max(0.0, prio_base + timeliness_bonus - lead_penalty):.2f}')

            batch_summary = ', '.join(
                f'{a.batch.batch_number} ({a.quantity})' for a in allocs
            )
            explanation = build_redistribution_explanation(
                source_facility_id=donor.facility_id,
                source_facility_name=donor.facility_name,
                destination_facility_id=rec.facility_id,
                destination_facility_name=rec.facility_name,
                medicine_name=rec.medicine_name,
                donor_usable_stock=donor.usable_stock,
                donor_projected_demand=donor.projected_demand,
                donor_safety_stock=donor.safety_stock,
                donor_transferable_surplus=donor.transferable_surplus,
                recipient_available_stock=rec.available_stock,
                recipient_shortage_quantity=rec.shortage_quantity,
                recipient_stockout_date=rec.estimated_stockout_date,
                proposed_quantity=total_alloc,
                lead_time_days=lead_days,
                estimated_arrival_date=arrival_date,
                arrives_before_stockout=arrives_before,
                batch_summary=batch_summary,
            )

            matches.append(
                ProposedMatch(
                    source_facility_id=donor.facility_id,
                    destination_facility_id=rec.facility_id,
                    medicine_id=rec.medicine_id,
                    route=route,
                    donor=donor,
                    recipient=rec,
                    proposed_quantity=total_alloc,
                    lead_time_days=lead_days,
                    estimated_arrival_date=arrival_date,
                    arrives_before_stockout=arrives_before,
                    recommendation_priority=rec.severity,
                    priority_score=score,
                    allocations=allocs,
                    explanation=explanation,
                )
            )

        if allocated_for_recipient == 0 and rec.severity == 'Critical':
            unresolved_critical += 1

    return MatchingResult(
        donors_count=len({d.facility_id for d in donors.values()}),
        recipients_count=len({r.facility_id for r in recipients}),
        shortage_medicines_count=len({r.medicine_id for r in recipients}),
        matches=matches,
        rejected_expiry=rejected_expiry,
        rejected_insufficient_surplus=rejected_insufficient_surplus,
        rejected_route=rejected_route,
        unresolved_critical_count=unresolved_critical,
    )
