from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from core.utils import get_reference_date
from facilities.models import Facility
from forecasting.models import ConsumptionHistory, ForecastResult
from inventory.models import Inventory, MedicineBatch

from .forms import MedicineForm
from .models import Medicine


def index(request):
    """Display the Medicine Master catalog with search, filters, and pagination."""
    queryset = Medicine.objects.all()

    search_query = request.GET.get('q', '').strip()
    category_filter = request.GET.get('category', '').strip()
    dosage_filter = request.GET.get('dosage_form', '').strip()
    essential_filter = request.GET.get('essential', '').strip().upper()

    if search_query:
        queryset = queryset.filter(
            Q(medicine_id__icontains=search_query)
            | Q(medicine_name__icontains=search_query)
            | Q(generic_name__icontains=search_query)
            | Q(brand_name__icontains=search_query)
        )
    if category_filter:
        queryset = queryset.filter(category=category_filter)
    if dosage_filter:
        queryset = queryset.filter(dosage_form=dosage_filter)
    if essential_filter == 'Y':
        queryset = queryset.filter(essential_medicine_flag=True)
    elif essential_filter == 'N':
        queryset = queryset.filter(essential_medicine_flag=False)

    paginator = Paginator(queryset.order_by('medicine_id'), 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    categories = Medicine.objects.values_list('category', flat=True).distinct().order_by('category')
    dosage_forms = Medicine.objects.values_list('dosage_form', flat=True).distinct().order_by('dosage_form')

    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'medicines',
        'page_title': 'Medicine Master',
        'page_subtitle': 'Standardized formulary catalog, dosage forms, units, and essential medicine classifications.',
        'page_obj': page_obj,
        'total_count': paginator.count,
        'categories': categories,
        'dosage_forms': dosage_forms,
        'search_query': search_query,
        'category_filter': category_filter,
        'dosage_filter': dosage_filter,
        'essential_filter': essential_filter,
        'query_string': query_params.urlencode(),
    }
    return render(request, 'medicines/index.html', context)


def detail(request, medicine_id: str):
    """Display full medicine specification, facility stock, and FEFO batch breakdown."""
    medicine = get_object_or_404(Medicine, medicine_id=medicine_id)
    reference_date = get_reference_date()

    inventory_rows = (
        Inventory.objects.filter(medicine=medicine)
        .select_related('facility')
        .order_by('facility__facility_id')
    )
    batches = (
        MedicineBatch.objects.filter(medicine=medicine)
        .select_related('facility', 'supplier', 'purchase_order')
        .order_by('expiry_date', 'batch_id')
    )

    totals = inventory_rows.aggregate(
        total_current=Sum('current_stock'),
        total_reserved=Sum('reserved_stock'),
        total_quarantined=Sum('quarantined_stock'),
        total_expired=Sum('expired_stock_pending_disposal'),
    )
    total_current = totals['total_current'] or 0
    total_reserved = totals['total_reserved'] or 0

    annotated_batches = [
        {
            'batch': b,
            'expiry_class': b.get_expiry_classification(reference_date),
            'days_left': b.days_until_expiry(reference_date),
        }
        for b in batches
    ]

    # Forecast visualization: historical daily consumption vs predicted daily consumption
    horizon_raw = request.GET.get('horizon', '30').strip()
    horizon = int(horizon_raw) if horizon_raw in ('7', '14', '30') else 30
    facility_filter = request.GET.get('facility', '').strip()

    hist_start = reference_date - timedelta(days=30)
    hist_qs = ConsumptionHistory.objects.filter(
        medicine=medicine,
        consumption_date__gte=hist_start,
        consumption_date__lt=reference_date,
    )
    fcst_qs = ForecastResult.objects.filter(
        medicine=medicine,
        forecast_date__gte=reference_date,
        forecast_date__lt=reference_date + timedelta(days=horizon),
    )
    if facility_filter:
        hist_qs = hist_qs.filter(facility_id=facility_filter)
        fcst_qs = fcst_qs.filter(facility_id=facility_filter)

    hist_daily = (
        hist_qs.values('consumption_date')
        .annotate(qty=Sum('quantity_consumed'))
        .order_by('consumption_date')
    )
    fcst_daily = (
        fcst_qs.values('forecast_date')
        .annotate(qty=Sum('predicted_daily_consumption'))
        .order_by('forecast_date')
    )

    hist_map = {r['consumption_date'].isoformat(): float(r['qty']) for r in hist_daily}
    fcst_map = {r['forecast_date'].isoformat(): round(float(r['qty']), 2) for r in fcst_daily}
    all_dates = sorted(set(hist_map.keys()) | set(fcst_map.keys()))

    forecast_chart_data = {
        'labels': all_dates,
        'historical': [hist_map.get(d, None) for d in all_dates],
        'predicted': [fcst_map.get(d, None) for d in all_dates],
    }
    facilities = Facility.objects.order_by('facility_id')

    context = {
        'active_nav': 'medicines',
        'page_title': medicine.medicine_name,
        'page_subtitle': f'{medicine.medicine_id} · {medicine.generic_name} · {medicine.category}',
        'medicine': medicine,
        'inventory_rows': inventory_rows,
        'annotated_batches': annotated_batches,
        'reference_date': reference_date,
        'total_current': total_current,
        'total_reserved': total_reserved,
        'total_available': max(0, total_current - total_reserved),
        'total_quarantined': totals['total_quarantined'] or 0,
        'total_expired': totals['total_expired'] or 0,
        'horizon': horizon,
        'facility_filter': facility_filter,
        'facilities': facilities,
        'forecast_chart_data': forecast_chart_data,
    }
    return render(request, 'medicines/detail.html', context)


@login_required
@permission_required('medicines.add_medicine', raise_exception=True)
def add_medicine(request):
    """Allow authorized administrators to add a new medicine to the master catalog."""
    if request.method == 'POST':
        form = MedicineForm(request.POST)
        if form.is_valid():
            medicine = form.save()
            messages.success(request, f'Medicine {medicine.medicine_id} ({medicine.medicine_name}) added.')
            return redirect('medicines:detail', medicine_id=medicine.medicine_id)
    else:
        form = MedicineForm()

    context = {
        'active_nav': 'medicines',
        'page_title': 'Add Medicine',
        'page_subtitle': 'Register a new formulary item in the Medicine Master catalog.',
        'form': form,
    }
    return render(request, 'medicines/add.html', context)
