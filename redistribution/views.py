from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.services import enforce_facility_access, get_authorized_facility_ids
from core.services.ai.decision_explainer import get_redistribution_explanation
from facilities.models import Facility
from forecasting.models import StockoutPrediction
from medicines.models import Medicine

from .models import RedistributionProposal
from .services.redistribution_engine import (
    approve_proposal,
    cancel_proposal,
    dispatch_proposal,
    receive_proposal,
    reject_proposal,
)


def index(request):
    """Display Redistribution overview metrics and filterable opportunity table."""
    queryset = RedistributionProposal.objects.select_related(
        'source_facility',
        'destination_facility',
        'medicine',
        'route',
    )
    if request.user.is_authenticated and not request.user.is_superuser:
        auth_ids = get_authorized_facility_ids(request.user)
        queryset = queryset.filter(
            Q(source_facility_id__in=auth_ids) | Q(destination_facility_id__in=auth_ids)
        )

    medicine_filter = request.GET.get('medicine', '').strip()
    source_filter = request.GET.get('source', '').strip()
    dest_filter = request.GET.get('destination', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    status_filter = request.GET.get('status', '').strip()

    if medicine_filter:
        queryset = queryset.filter(medicine_id=medicine_filter)
    if source_filter:
        queryset = queryset.filter(source_facility_id=source_filter)
    if dest_filter:
        queryset = queryset.filter(destination_facility_id=dest_filter)
    if priority_filter:
        queryset = queryset.filter(recommendation_priority=priority_filter)
    if status_filter:
        queryset = queryset.filter(status=status_filter)

    queryset = queryset.order_by('-priority_score', 'estimated_arrival_date', 'proposal_id')

    paginator = Paginator(queryset, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    active_proposals = RedistributionProposal.objects.filter(
        status__in=[
            RedistributionProposal.Status.PROPOSED,
            RedistributionProposal.Status.APPROVED,
        ]
    )
    donor_facility_count = active_proposals.values('source_facility_id').distinct().count()
    recipient_facility_count = active_proposals.values('destination_facility_id').distinct().count()
    feasible_count = active_proposals.count()
    total_proposed_qty = active_proposals.aggregate(total=Sum('proposed_quantity'))['total'] or 0

    covered_pairs = set(
        active_proposals.values_list('destination_facility_id', 'medicine_id')
    )
    critical_pairs = list(
        StockoutPrediction.objects.filter(
            risk_level=StockoutPrediction.RiskLevel.CRITICAL
        ).values_list('facility_id', 'medicine_id')
    )
    unresolved_critical_count = sum(1 for p in critical_pairs if p not in covered_pairs)

    facilities = Facility.objects.order_by('facility_id')
    medicines = Medicine.objects.order_by('medicine_id')

    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'redistribution',
        'page_title': 'Redistribution',
        'page_subtitle': 'Decision-support transfer recommendations balancing surplus stock against projected shortages.',
        'page_obj': page_obj,
        'total_count': paginator.count,
        'donor_facility_count': donor_facility_count,
        'recipient_facility_count': recipient_facility_count,
        'feasible_count': feasible_count,
        'total_proposed_qty': total_proposed_qty,
        'unresolved_critical_count': unresolved_critical_count,
        'facilities': facilities,
        'medicines': medicines,
        'medicine_filter': medicine_filter,
        'source_filter': source_filter,
        'dest_filter': dest_filter,
        'priority_filter': priority_filter,
        'status_filter': status_filter,
        'status_choices': RedistributionProposal.Status.choices,
        'priority_choices': RedistributionProposal.Priority.choices,
        'query_string': query_params.urlencode(),
    }
    return render(request, 'redistribution/index.html', context)


def detail(request, proposal_id: str):
    """Display detailed proposal breakdown, batch FEFO allocations, and audit trail."""
    proposal = get_object_or_404(
        RedistributionProposal.objects.select_related(
            'source_facility',
            'destination_facility',
            'medicine',
            'route',
            'approved_by',
            'dispatched_by',
            'received_by',
        ),
        proposal_id=proposal_id,
    )
    enforce_facility_access(request, proposal.source_facility_id, proposal.destination_facility_id)
    items = proposal.items.select_related('source_batch', 'destination_batch').order_by('expiry_date_snapshot')
    audit_logs = proposal.audit_logs.select_related('actor').order_by('-created_at', '-id')
    ai_explanation = get_redistribution_explanation(
        proposal_id=proposal_id,
        reference_date=proposal.reference_date,
        force_refresh=(request.GET.get('refresh_ai') == '1'),
    )

    context = {
        'active_nav': 'redistribution',
        'page_title': f'Proposal {proposal.proposal_id}',
        'page_subtitle': (
            f'{proposal.source_facility.facility_name} -> {proposal.destination_facility.facility_name} · '
            f'{proposal.medicine.medicine_name}'
        ),
        'proposal': proposal,
        'items': items,
        'audit_logs': audit_logs,
        'ai_explanation': ai_explanation,
    }
    return render(request, 'redistribution/detail.html', context)


@login_required
@permission_required('redistribution.change_redistributionproposal', raise_exception=True)
@require_POST
def transition_action(request, proposal_id: str, action: str):
    """Execute a permission-protected lifecycle transition on a redistribution proposal."""
    prop_obj = get_object_or_404(RedistributionProposal, proposal_id=proposal_id)
    enforce_facility_access(request, prop_obj.source_facility_id, prop_obj.destination_facility_id)
    notes = request.POST.get('notes', '').strip()
    handlers = {
        'approve': (approve_proposal, 'Proposal approved for dispatch.'),
        'reject': (reject_proposal, 'Proposal rejected.'),
        'dispatch': (dispatch_proposal, 'Transfer dispatched and source stock deducted.'),
        'receive': (receive_proposal, 'Transfer receipt confirmed and destination stock updated.'),
        'cancel': (cancel_proposal, 'Proposal cancelled.'),
    }
    if action not in handlers:
        messages.error(request, f'Unknown redistribution action "{action}".')
        return redirect('redistribution:detail', proposal_id=proposal_id)

    fn, success_msg = handlers[action]
    try:
        fn(proposal_id=proposal_id, actor=request.user, notes=notes)
        messages.success(request, success_msg)
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, 'message') else str(exc))

    return redirect('redistribution:detail', proposal_id=proposal_id)
