from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection
from django.db.models import Count, F, Q, Sum
from django.http import JsonResponse
from django.shortcuts import render

from core.services.ai.decision_explainer import get_daily_supply_summary
from core.services.ai.operational_assistant import answer_operational_question
from facilities.models import Facility
from forecasting.models import ConsumptionHistory, StockoutPrediction
from inventory.models import Inventory, MedicineBatch
from medicines.models import Medicine
from procurement.models import ProcurementAuditLog, ProcurementRecommendation, PurchaseOrder
from redistribution.models import RedistributionAuditLog, RedistributionProposal

from .utils import get_reference_date, render_module_placeholder


def overview(request):
    """Render the unified Supply Overview & Decision Intelligence dashboard."""
    reference_date = get_reference_date()
    d30 = reference_date + timedelta(days=30)

    total_facilities = Facility.objects.count()
    operational_facilities = Facility.objects.filter(operational_status='operational').count()
    total_medicines = Medicine.objects.count()
    essential_medicines = Medicine.objects.filter(essential_medicine_flag=True).count()
    total_inventory_records = Inventory.objects.count()

    inv_agg = Inventory.objects.annotate(available_qty=F('current_stock') - F('reserved_stock')).aggregate(
        total_available=Sum('available_qty'),
    )

    pred_agg = StockoutPrediction.objects.aggregate(
        critical_count=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.CRITICAL)),
        high_count=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.HIGH)),
    )

    expiring_batches_qs = MedicineBatch.objects.filter(
        batch_status='active',
        expiry_date__gte=reference_date,
        expiry_date__lte=d30,
    ).select_related('facility', 'medicine')
    expiring_batch_count = expiring_batches_qs.count()
    medicines_nearing_expiry = expiring_batches_qs.values('medicine_id').distinct().count()

    open_red_qs = RedistributionProposal.objects.filter(
        status__in=[RedistributionProposal.Status.PROPOSED, RedistributionProposal.Status.APPROVED]
    ).select_related('source_facility', 'destination_facility', 'medicine')
    open_red_count = open_red_qs.count()

    covered_pairs = set(open_red_qs.values_list('destination_facility_id', 'medicine_id'))
    critical_pairs = list(
        StockoutPrediction.objects.filter(risk_level=StockoutPrediction.RiskLevel.CRITICAL).values_list(
            'facility_id', 'medicine_id'
        )
    )
    unresolved_shortages_count = sum(1 for p in critical_pairs if p not in covered_pairs)

    proc_awaiting_qs = ProcurementRecommendation.objects.filter(
        status=ProcurementRecommendation.Status.PROPOSED
    ).select_related('facility', 'medicine', 'selected_supplier')
    proc_awaiting_count = proc_awaiting_qs.count()

    outstanding_pos_count = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ]
    ).count()

    summary_metrics = [
        {
            'label': 'Healthcare Facilities',
            'value': f'{total_facilities:,}',
            'detail': f'{operational_facilities} operational · {total_facilities - operational_facilities} limited',
            'trend': f'{total_inventory_records:,} inventory pairs',
            'status': 'neutral',
            'icon': 'building',
        },
        {
            'label': 'Medicines Monitored',
            'value': f'{total_medicines:,}',
            'detail': f'{essential_medicines} essential · {total_medicines - essential_medicines} standard',
            'trend': f'{(inv_agg["total_available"] or 0):,} available units',
            'status': 'healthy',
            'icon': 'pill',
        },
        {
            'label': 'Critical / High Stockouts',
            'value': f'{(pred_agg["critical_count"] or 0):,} / {(pred_agg["high_count"] or 0):,}',
            'detail': f'{unresolved_shortages_count} critical unresolved by transfer',
            'trend': 'From 30d forecast simulation',
            'status': 'critical',
            'icon': 'alert-triangle',
        },
        {
            'label': 'Medicines Nearing Expiry',
            'value': f'{medicines_nearing_expiry:,}',
            'detail': f'{expiring_batch_count} active batches within 30 days',
            'trend': f'As of {reference_date.isoformat()}',
            'status': 'warning',
            'icon': 'clock',
        },
    ]

    # Highest-priority shortage alerts
    shortage_alerts = (
        StockoutPrediction.objects.select_related('facility', 'medicine')
        .filter(risk_level__in=[StockoutPrediction.RiskLevel.CRITICAL, StockoutPrediction.RiskLevel.HIGH])
        .order_by('days_until_stockout', 'facility_id')[:5]
    )

    # Top redistribution opportunities & unresolved procurement requirements
    top_redistribution = open_red_qs.order_by('-priority_score', 'estimated_arrival_date')[:5]
    top_procurement = proc_awaiting_qs.order_by('-required_quantity')[:5]
    top_expiry_risks = expiring_batches_qs.order_by('expiry_date', '-quantity_remaining')[:5]

    # Recent operational decisions
    recent_decisions = []
    for log in RedistributionAuditLog.objects.select_related('proposal', 'actor').order_by('-created_at')[:4]:
        recent_decisions.append(
            {
                'module': 'Redistribution',
                'ref_id': log.proposal_id,
                'event': log.get_event_type_display(),
                'notes': log.notes,
                'timestamp': log.created_at,
            }
        )
    for log in ProcurementAuditLog.objects.select_related('recommendation', 'actor').order_by('-created_at')[:4]:
        recent_decisions.append(
            {
                'module': 'Procurement',
                'ref_id': log.recommendation_id,
                'event': log.get_event_type_display(),
                'notes': log.notes,
                'timestamp': log.created_at,
            }
        )
    recent_decisions.sort(key=lambda x: x['timestamp'], reverse=True)
    recent_decisions = recent_decisions[:6]

    # 30-day daily consumption chart
    trend_start = reference_date - timedelta(days=30)
    daily_consumption_qs = (
        ConsumptionHistory.objects.filter(
            consumption_date__gte=trend_start,
            consumption_date__lt=reference_date,
        )
        .values('consumption_date')
        .annotate(total_qty=Sum('quantity_consumed'))
        .order_by('consumption_date')
    )
    consumption_trend = {
        'labels': [row['consumption_date'].strftime('%b %d') for row in daily_consumption_qs],
        'daily_consumption': [row['total_qty'] for row in daily_consumption_qs],
    }

    daily_summary = get_daily_supply_summary(
        reference_date=reference_date,
        force_refresh=(request.GET.get('refresh_ai') == '1'),
    )

    context = {
        'active_nav': 'overview',
        'page_title': 'Supply Overview',
        'page_subtitle': 'Unified medicine availability, stockout intelligence, redistribution, and procurement status.',
        'reference_date': reference_date,
        'summary_metrics': summary_metrics,
        'open_red_count': open_red_count,
        'unresolved_shortages_count': unresolved_shortages_count,
        'proc_awaiting_count': proc_awaiting_count,
        'outstanding_pos_count': outstanding_pos_count,
        'shortage_alerts': shortage_alerts,
        'top_redistribution': top_redistribution,
        'top_procurement': top_procurement,
        'top_expiry_risks': top_expiry_risks,
        'recent_decisions': recent_decisions,
        'consumption_trend': consumption_trend,
        'ai_explanation': daily_summary,
    }
    return render(request, 'core/overview.html', context)


@login_required
def assistant(request):
    """MedRelay Operational Assistant grounded in authorized database queries."""
    reference_date = get_reference_date()
    question = ''
    answer = None

    if request.method == 'POST':
        question = request.POST.get('question', '').strip()
        answer = answer_operational_question(
            user=request.user,
            question=question,
            reference_date=reference_date,
        )
    elif request.GET.get('q'):
        question = request.GET.get('q', '').strip()
        answer = answer_operational_question(
            user=request.user,
            question=question,
            reference_date=reference_date,
        )

    sample_questions = [
        'Which facilities are at the highest stockout risk?',
        'Which medicines are likely to run out in the next seven days?',
        'Which facilities have transferable medicine surplus?',
        'What procurement recommendations are awaiting approval?',
        'Which medicines are nearing expiry?',
        'Summarise the current supply situation across all facilities.',
    ]

    context = {
        'active_nav': 'assistant',
        'page_title': 'Operational Assistant',
        'page_subtitle': 'Query verified supply-chain data across your authorized healthcare facilities.',
        'reference_date': reference_date,
        'question': question,
        'answer': answer,
        'sample_questions': sample_questions,
    }
    return render(request, 'core/assistant.html', context)


def health_check(request):
    """Lightweight health-check endpoint for load balancers without exposing sensitive details."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        return JsonResponse({'status': 'ok', 'database': 'connected'}, status=200)
    except DatabaseError:
        return JsonResponse({'status': 'error', 'database': 'unavailable'}, status=503)


def reports(request):
    """Foundation placeholder for network supply and compliance reports."""
    return render_module_placeholder(
        request,
        nav_key='reports',
        title='Reports',
        subtitle='Audit-ready supply chain, wastage, and facility compliance reporting.',
        app_name='core',
        planned_capabilities=[
            'Scheduled facility stock health and par-compliance exports',
            'Expiry wastage reduction and FEFO adherence summaries',
            'Redistribution transfer audit logs and cold-chain exception reports',
        ],
    )
