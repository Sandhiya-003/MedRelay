import csv
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.services import enforce_facility_access, scope_queryset_to_user_facilities
from core.services.ai.decision_explainer import get_procurement_explanation
from core.utils import get_reference_date
from facilities.models import Facility
from forecasting.models import ConsumptionHistory, StockoutPrediction
from medicines.models import Medicine

from .models import ProcurementRecommendation, PurchaseOrder, Supplier
from .services.procurement_workflow import (
    approve_recommendation,
    cancel_recommendation,
    convert_to_purchase_order,
    reject_recommendation,
)


def _filter_recommendations(request):
    """Apply shared query filters and sorting for dashboard and CSV export."""
    queryset = ProcurementRecommendation.objects.select_related(
        'facility',
        'medicine',
        'selected_supplier',
    )
    queryset = scope_queryset_to_user_facilities(request, queryset)

    search_query = request.GET.get('q', '').strip()
    facility_filter = request.GET.get('facility', '').strip()
    category_filter = request.GET.get('category', '').strip()
    risk_filter = request.GET.get('risk', '').strip()
    supplier_filter = request.GET.get('supplier', '').strip()
    status_filter = request.GET.get('status', '').strip()
    sort_param = request.GET.get('sort', '').strip()

    if search_query:
        queryset = queryset.filter(
            Q(recommendation_id__icontains=search_query)
            | Q(medicine__medicine_name__icontains=search_query)
            | Q(medicine__medicine_id__icontains=search_query)
            | Q(facility__facility_name__icontains=search_query)
        )
    if facility_filter:
        queryset = queryset.filter(facility_id=facility_filter)
    if category_filter:
        queryset = queryset.filter(medicine__category=category_filter)
    if risk_filter:
        queryset = queryset.filter(risk_level=risk_filter)
    if supplier_filter:
        queryset = queryset.filter(selected_supplier_id=supplier_filter)
    if status_filter:
        queryset = queryset.filter(status=status_filter)

    if sort_param == 'qty_desc':
        queryset = queryset.order_by('-recommended_order_quantity', 'facility_id', 'medicine_id')
    elif sort_param == 'cost_desc':
        queryset = queryset.order_by('-estimated_total_cost', 'facility_id', 'medicine_id')
    elif sort_param == 'delivery_asc':
        queryset = queryset.order_by('expected_delivery_date', 'facility_id', 'medicine_id')
    else:
        queryset = queryset.order_by('facility_id', 'medicine_id', 'recommendation_id')

    filter_ctx = {
        'search_query': search_query,
        'facility_filter': facility_filter,
        'category_filter': category_filter,
        'risk_filter': risk_filter,
        'supplier_filter': supplier_filter,
        'status_filter': status_filter,
        'sort_param': sort_param,
    }
    return queryset, filter_ctx


def index(request):
    """Display Procurement dashboard metrics and filterable recommendations table."""
    queryset, filter_ctx = _filter_recommendations(request)
    paginator = Paginator(queryset, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    open_recs = ProcurementRecommendation.objects.filter(
        status__in=[
            ProcurementRecommendation.Status.PROPOSED,
            ProcurementRecommendation.Status.APPROVED,
        ]
    )
    rec_agg = open_recs.aggregate(
        open_count=Count('recommendation_id'),
        critical_count=Count('recommendation_id', filter=Q(risk_level=ProcurementRecommendation.RiskLevel.CRITICAL)),
        awaiting_approval=Count('recommendation_id', filter=Q(status=ProcurementRecommendation.Status.PROPOSED)),
        approved_value=Sum(
            'estimated_total_cost',
            filter=Q(status=ProcurementRecommendation.Status.APPROVED),
        ),
    )

    open_pos = PurchaseOrder.objects.filter(
        order_status__in=[
            PurchaseOrder.OrderStatus.PENDING,
            PurchaseOrder.OrderStatus.DELAYED,
            PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
        ]
    ).aggregate(
        po_count=Count('purchase_order_id'),
        incoming_qty=Sum(F('ordered_quantity') - F('received_quantity')),
    )

    facilities = Facility.objects.order_by('facility_id')
    categories = Medicine.objects.values_list('category', flat=True).distinct().order_by('category')
    suppliers = Supplier.objects.exclude(supplier_status=Supplier.SupplierStatus.INACTIVE).order_by('supplier_id')

    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'procurement',
        'page_title': 'Procurement',
        'page_subtitle': 'Data-driven replenishment recommendations for shortages not resolved by redistribution.',
        'page_obj': page_obj,
        'total_count': paginator.count,
        'open_count': rec_agg['open_count'] or 0,
        'critical_count': rec_agg['critical_count'] or 0,
        'awaiting_approval': rec_agg['awaiting_approval'] or 0,
        'approved_value': rec_agg['approved_value'] or 0,
        'outstanding_po_count': open_pos['po_count'] or 0,
        'expected_incoming_qty': open_pos['incoming_qty'] or 0,
        'facilities': facilities,
        'categories': categories,
        'suppliers': suppliers,
        'status_choices': ProcurementRecommendation.Status.choices,
        'risk_choices': ProcurementRecommendation.RiskLevel.choices,
        'query_string': query_params.urlencode(),
        **filter_ctx,
    }
    return render(request, 'procurement/index.html', context)


def export_csv(request):
    """Export currently filtered procurement recommendations to CSV."""
    queryset, _ = _filter_recommendations(request)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="medrelay_procurement_recommendations.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'recommendation_id',
        'facility_id',
        'facility_name',
        'medicine_id',
        'medicine_name',
        'current_usable_stock',
        'required_quantity',
        'recommended_order_quantity',
        'selected_supplier_id',
        'selected_supplier_name',
        'expected_delivery_date',
        'estimated_unit_price',
        'estimated_total_cost',
        'risk_level',
        'resolution_classification',
        'status',
    ])

    for rec in queryset:
        writer.writerow([
            rec.recommendation_id,
            rec.facility_id,
            rec.facility.facility_name,
            rec.medicine_id,
            rec.medicine.medicine_name,
            rec.current_usable_stock,
            rec.required_quantity,
            rec.recommended_order_quantity,
            rec.selected_supplier_id or '',
            rec.selected_supplier.supplier_name if rec.selected_supplier else '',
            rec.expected_delivery_date.isoformat() if rec.expected_delivery_date else '',
            str(rec.estimated_unit_price) if rec.estimated_unit_price is not None else '',
            str(rec.estimated_total_cost) if rec.estimated_total_cost is not None else '',
            rec.risk_level,
            rec.resolution_classification,
            rec.status,
        ])
    return response


def detail(request, recommendation_id: str):
    """Display full procurement calculation breakdown, supplier ranking, and workflow."""
    rec = get_object_or_404(
        ProcurementRecommendation.objects.select_related(
            'facility',
            'medicine',
            'selected_supplier',
            'approved_by',
            'reviewed_by',
        ),
        recommendation_id=recommendation_id,
    )
    enforce_facility_access(request, rec.facility_id)
    reference_date = get_reference_date()

    stockout_pred = StockoutPrediction.objects.filter(
        facility_id=rec.facility_id,
        medicine_id=rec.medicine_id,
    ).first()

    hist_agg = ConsumptionHistory.objects.filter(
        facility_id=rec.facility_id,
        medicine_id=rec.medicine_id,
        consumption_date__gte=reference_date - timedelta(days=30),
        consumption_date__lt=reference_date,
    ).aggregate(total_30d=Sum('quantity_consumed'))

    incoming_pos = (
        PurchaseOrder.objects.filter(
            facility_id=rec.facility_id,
            medicine_id=rec.medicine_id,
            order_status__in=[
                PurchaseOrder.OrderStatus.PENDING,
                PurchaseOrder.OrderStatus.DELAYED,
                PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
            ],
            expected_delivery_date__gte=reference_date,
        )
        .select_related('supplier')
        .order_by('expected_delivery_date')
    )

    audit_logs = rec.audit_logs.select_related('actor').order_by('-created_at', '-id')
    generated_po = getattr(rec, 'generated_purchase_order', None)
    ai_explanation = get_procurement_explanation(
        recommendation_id=recommendation_id,
        reference_date=rec.reference_date,
        force_refresh=(request.GET.get('refresh_ai') == '1'),
    )

    context = {
        'active_nav': 'procurement',
        'page_title': f'Recommendation {rec.recommendation_id}',
        'page_subtitle': f'{rec.facility.facility_name} ({rec.facility_id}) · {rec.medicine.medicine_name}',
        'rec': rec,
        'stockout_pred': stockout_pred,
        'hist_30d_total': hist_agg['total_30d'] or 0,
        'incoming_pos': incoming_pos,
        'audit_logs': audit_logs,
        'generated_po': generated_po,
        'ai_explanation': ai_explanation,
    }
    return render(request, 'procurement/detail.html', context)


def reports(request):
    """Display facility-wise, medicine-wise, and supplier-wise procurement planning reports."""
    open_recs = ProcurementRecommendation.objects.filter(
        status__in=[
            ProcurementRecommendation.Status.PROPOSED,
            ProcurementRecommendation.Status.APPROVED,
        ]
    )

    by_facility = (
        open_recs.values('facility_id', 'facility__facility_name')
        .annotate(
            rec_count=Count('recommendation_id'),
            critical_count=Count('recommendation_id', filter=Q(risk_level='Critical')),
            total_qty=Sum('recommended_order_quantity'),
            total_cost=Sum('estimated_total_cost'),
        )
        .order_by('-total_cost', 'facility_id')
    )

    by_medicine = (
        open_recs.values('medicine_id', 'medicine__medicine_name', 'medicine__category')
        .annotate(
            rec_count=Count('recommendation_id'),
            total_qty=Sum('recommended_order_quantity'),
            total_cost=Sum('estimated_total_cost'),
        )
        .order_by('-total_qty', 'medicine_id')[:15]
    )

    by_supplier = (
        open_recs.values('selected_supplier_id', 'selected_supplier__supplier_name')
        .annotate(
            rec_count=Count('recommendation_id'),
            total_qty=Sum('recommended_order_quantity'),
            total_cost=Sum('estimated_total_cost'),
        )
        .order_by('-total_cost', 'selected_supplier_id')
    )

    critical_unresolved = (
        open_recs.filter(
            risk_level=ProcurementRecommendation.RiskLevel.CRITICAL,
            resolution_classification=ProcurementRecommendation.ResolutionClass.REDISTRIBUTION_UNAVAILABLE,
        )
        .select_related('facility', 'medicine', 'selected_supplier')
        .order_by('-required_quantity')[:15]
    )

    incoming_supply = (
        PurchaseOrder.objects.filter(
            order_status__in=[
                PurchaseOrder.OrderStatus.PENDING,
                PurchaseOrder.OrderStatus.DELAYED,
                PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
            ]
        )
        .aggregate(
            open_orders=Count('purchase_order_id'),
            expected_units=Sum(F('ordered_quantity') - F('received_quantity')),
        )
    )

    context = {
        'active_nav': 'procurement',
        'page_title': 'Procurement Planning Reports',
        'page_subtitle': 'Facility, medicine, and supplier breakdowns of unresolved procurement requirements.',
        'by_facility': by_facility,
        'by_medicine': by_medicine,
        'by_supplier': by_supplier,
        'critical_unresolved': critical_unresolved,
        'incoming_supply': incoming_supply,
    }
    return render(request, 'procurement/reports.html', context)


@login_required
@permission_required('procurement.change_procurementrecommendation', raise_exception=True)
@require_POST
def transition_action(request, recommendation_id: str, action: str):
    """Execute a permission-protected procurement recommendation lifecycle action."""
    rec_obj = get_object_or_404(ProcurementRecommendation, recommendation_id=recommendation_id)
    enforce_facility_access(request, rec_obj.facility_id)
    notes = request.POST.get('notes', '').strip()
    try:
        if action == 'approve':
            approve_recommendation(recommendation_id=recommendation_id, actor=request.user, notes=notes)
            messages.success(request, 'Recommendation approved.')
        elif action == 'reject':
            reject_recommendation(recommendation_id=recommendation_id, actor=request.user, notes=notes)
            messages.success(request, 'Recommendation rejected.')
        elif action == 'cancel':
            cancel_recommendation(recommendation_id=recommendation_id, actor=request.user, notes=notes)
            messages.success(request, 'Recommendation cancelled.')
        elif action == 'create_po':
            po = convert_to_purchase_order(recommendation_id=recommendation_id, actor=request.user, notes=notes)
            messages.success(request, f'Purchase Order {po.purchase_order_id} created.')
        else:
            messages.error(request, f'Unknown procurement action "{action}".')
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, 'message') else str(exc))

    return redirect('procurement:detail', recommendation_id=recommendation_id)
