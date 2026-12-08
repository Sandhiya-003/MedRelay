from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, render

from accounts.services import enforce_facility_access, scope_queryset_to_user_facilities
from core.services.ai.decision_explainer import get_stockout_explanation
from facilities.models import Facility
from medicines.models import Medicine
from procurement.models import PurchaseOrder

from .models import ForecastResult, ModelEvaluation, StockoutPrediction


def index(request):
    """Display Stock Predictions overview metrics, model evaluation, and stockout alerts table."""
    queryset = StockoutPrediction.objects.select_related('facility', 'medicine')
    queryset = scope_queryset_to_user_facilities(request, queryset)

    search_query = request.GET.get('q', '').strip()
    facility_filter = request.GET.get('facility', '').strip()
    category_filter = request.GET.get('category', '').strip()
    risk_filter = request.GET.get('risk', '').strip()

    if search_query:
        queryset = queryset.filter(
            Q(medicine__medicine_name__icontains=search_query)
            | Q(medicine__medicine_id__icontains=search_query)
            | Q(facility__facility_name__icontains=search_query)
        )
    if facility_filter:
        queryset = queryset.filter(facility_id=facility_filter)
    if category_filter:
        queryset = queryset.filter(medicine__category=category_filter)
    if risk_filter:
        queryset = queryset.filter(risk_level=risk_filter)

    queryset = queryset.order_by('days_until_stockout', 'facility_id', 'medicine_id')

    paginator = Paginator(queryset, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    agg = StockoutPrediction.objects.aggregate(
        critical_count=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.CRITICAL)),
        high_count=Count('id', filter=Q(risk_level=StockoutPrediction.RiskLevel.HIGH)),
        safety_breach_count=Count('id', filter=Q(safety_breach_date__isnull=False)),
        avg_days=Avg('days_until_stockout'),
    )
    latest_pred = StockoutPrediction.objects.order_by('-generated_at').values('generated_at', 'reference_date').first()
    evaluations = ModelEvaluation.objects.filter(evaluation_scope='global').order_by('wape', 'mae')

    facilities = Facility.objects.order_by('facility_id')
    categories = Medicine.objects.values_list('category', flat=True).distinct().order_by('category')

    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'predictions',
        'page_title': 'Stock Predictions',
        'page_subtitle': 'ML demand forecasts combined with deterministic day-by-day stockout risk projections.',
        'page_obj': page_obj,
        'total_count': paginator.count,
        'critical_count': agg['critical_count'] or 0,
        'high_count': agg['high_count'] or 0,
        'safety_breach_count': agg['safety_breach_count'] or 0,
        'avg_days_to_stockout': round(float(agg['avg_days']), 1) if agg['avg_days'] is not None else None,
        'forecast_generated_at': latest_pred['generated_at'] if latest_pred else None,
        'reference_date': latest_pred['reference_date'] if latest_pred else None,
        'evaluations': evaluations,
        'facilities': facilities,
        'categories': categories,
        'search_query': search_query,
        'facility_filter': facility_filter,
        'category_filter': category_filter,
        'risk_filter': risk_filter,
        'query_string': query_params.urlencode(),
    }
    return render(request, 'forecasting/index.html', context)


def detail(request, facility_id: str, medicine_id: str):
    """Display Stockout Detail page with balance trajectory, PO arrivals, and explanation."""
    enforce_facility_access(request, facility_id)
    prediction = get_object_or_404(
        StockoutPrediction.objects.select_related('facility', 'medicine'),
        facility_id=facility_id,
        medicine_id=medicine_id,
    )

    incoming_pos = (
        PurchaseOrder.objects.filter(
            facility_id=facility_id,
            medicine_id=medicine_id,
            order_status__in=[
                PurchaseOrder.OrderStatus.PENDING,
                PurchaseOrder.OrderStatus.DELAYED,
                PurchaseOrder.OrderStatus.PARTIALLY_FULFILLED,
            ],
            expected_delivery_date__gte=prediction.reference_date,
        )
        .select_related('supplier')
        .order_by('expected_delivery_date')
    )

    forecasts = ForecastResult.objects.filter(
        facility_id=facility_id,
        medicine_id=medicine_id,
        forecast_date__gte=prediction.reference_date,
    ).order_by('forecast_date')

    trajectory = prediction.daily_projection_json or []
    chart_payload = {
        'labels': [row['date'] for row in trajectory],
        'closing_stock': [row['closing'] for row in trajectory],
        'safety_stock': [prediction.safety_stock for _ in trajectory],
        'daily_demand': [row['demand'] for row in trajectory],
    }

    ai_explanation = get_stockout_explanation(
        facility_id=facility_id,
        medicine_id=medicine_id,
        reference_date=prediction.reference_date,
        force_refresh=(request.GET.get('refresh_ai') == '1'),
    )

    context = {
        'active_nav': 'predictions',
        'page_title': f'{prediction.medicine.medicine_name} · {prediction.facility.facility_id}',
        'page_subtitle': f'{prediction.facility.facility_name} · Stockout Risk Projection',
        'prediction': prediction,
        'incoming_pos': incoming_pos,
        'forecasts': forecasts,
        'trajectory': trajectory,
        'chart_payload': chart_payload,
        'ai_explanation': ai_explanation,
    }
    return render(request, 'forecasting/detail.html', context)
