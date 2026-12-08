from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.shortcuts import render

from accounts.services import scope_queryset_to_user_facilities
from core.utils import get_reference_date
from facilities.models import Facility
from medicines.models import Medicine

from .models import Inventory, MedicineBatch


def index(request):
    """Display facility-level medicine inventory with SQL-annotated available stock and status filters."""
    queryset = Inventory.objects.select_related('facility', 'medicine').annotate(
        available_qty=F('current_stock') - F('reserved_stock')
    )
    queryset = scope_queryset_to_user_facilities(request, queryset)

    search_query = request.GET.get('q', '').strip()
    facility_filter = request.GET.get('facility', '').strip()
    category_filter = request.GET.get('category', '').strip()
    status_filter = request.GET.get('status', '').strip()
    sort_param = request.GET.get('sort', '').strip()

    if search_query:
        queryset = queryset.filter(
            Q(medicine__medicine_name__icontains=search_query)
            | Q(medicine__generic_name__icontains=search_query)
            | Q(medicine__medicine_id__icontains=search_query)
            | Q(facility__facility_name__icontains=search_query)
        )
    if facility_filter:
        queryset = queryset.filter(facility_id=facility_filter)
    if category_filter:
        queryset = queryset.filter(medicine__category=category_filter)

    if status_filter == 'Critical':
        queryset = queryset.filter(Q(available_qty=0) | Q(available_qty__lt=F('safety_stock')))
    elif status_filter == 'Low':
        queryset = queryset.filter(
            available_qty__gte=F('safety_stock'),
            available_qty__lte=F('reorder_level'),
        ).exclude(available_qty=0)
    elif status_filter == 'Surplus':
        queryset = queryset.filter(available_qty__gt=F('reorder_level') * 2).filter(
            available_qty__gt=F('minimum_stock_level') * 2
        )
    elif status_filter == 'Adequate':
        queryset = queryset.filter(available_qty__gt=F('reorder_level')).filter(
            Q(available_qty__lte=F('reorder_level') * 2)
            | Q(available_qty__lte=F('minimum_stock_level') * 2)
        )

    if sort_param == 'avail_asc':
        queryset = queryset.order_by('available_qty', 'facility_id', 'medicine_id')
    elif sort_param == 'avail_desc':
        queryset = queryset.order_by('-available_qty', 'facility_id', 'medicine_id')
    else:
        queryset = queryset.order_by('facility_id', 'medicine_id')

    paginator = Paginator(queryset, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    facilities = Facility.objects.order_by('facility_id')
    categories = Medicine.objects.values_list('category', flat=True).distinct().order_by('category')

    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'inventory',
        'page_title': 'Inventory Management',
        'page_subtitle': 'Facility-level stock balances, reserved allocations, safety buffers, and replenishment thresholds.',
        'page_obj': page_obj,
        'total_count': paginator.count,
        'facilities': facilities,
        'categories': categories,
        'search_query': search_query,
        'facility_filter': facility_filter,
        'category_filter': category_filter,
        'status_filter': status_filter,
        'sort_param': sort_param,
        'query_string': query_params.urlencode(),
    }
    return render(request, 'inventory/index.html', context)


def expiry_monitor(request):
    """Display Batch & Expiry Management with FEFO ordering and configurable reference date."""
    reference_date = get_reference_date()
    d30 = reference_date + timedelta(days=30)
    d60 = reference_date + timedelta(days=60)
    d90 = reference_date + timedelta(days=90)

    queryset = MedicineBatch.objects.select_related('facility', 'medicine', 'supplier', 'purchase_order')
    queryset = scope_queryset_to_user_facilities(request, queryset)

    search_query = request.GET.get('q', '').strip()
    facility_filter = request.GET.get('facility', '').strip()
    status_filter = request.GET.get('batch_status', '').strip()
    expiry_filter = request.GET.get('expiry_window', '').strip()

    if search_query:
        queryset = queryset.filter(
            Q(batch_number__icontains=search_query)
            | Q(batch_id__icontains=search_query)
            | Q(medicine__medicine_name__icontains=search_query)
            | Q(medicine__medicine_id__icontains=search_query)
        )
    if facility_filter:
        queryset = queryset.filter(facility_id=facility_filter)
    if status_filter:
        queryset = queryset.filter(batch_status=status_filter)

    if expiry_filter == 'expired':
        queryset = queryset.filter(Q(batch_status='expired') | Q(expiry_date__lt=reference_date))
    elif expiry_filter == '30d':
        queryset = queryset.filter(
            batch_status='active',
            expiry_date__gte=reference_date,
            expiry_date__lte=d30,
        )
    elif expiry_filter == '60d':
        queryset = queryset.filter(
            batch_status='active',
            expiry_date__gt=d30,
            expiry_date__lte=d60,
        )
    elif expiry_filter == '90d':
        queryset = queryset.filter(
            batch_status='active',
            expiry_date__gt=d60,
            expiry_date__lte=d90,
        )
    elif expiry_filter == 'safe':
        queryset = queryset.filter(
            batch_status='active',
            expiry_date__gt=d90,
        )

    # FEFO (First Expiry, First Out): earliest expiry first
    queryset = queryset.order_by('expiry_date', 'batch_id')

    paginator = Paginator(queryset, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    batch_rows = [
        {
            'batch': b,
            'expiry_class': b.get_expiry_classification(reference_date),
            'days_left': b.days_until_expiry(reference_date),
            'is_usable': b.batch_status == MedicineBatch.BatchStatus.ACTIVE and b.expiry_date >= reference_date,
        }
        for b in page_obj.object_list
    ]

    # Usable stock excludes expired and quarantined batches
    summary_agg = MedicineBatch.objects.aggregate(
        usable_units=Sum('quantity_remaining', filter=Q(batch_status='active', expiry_date__gte=reference_date)),
        expiring_30d_units=Sum(
            'quantity_remaining',
            filter=Q(batch_status='active', expiry_date__gte=reference_date, expiry_date__lte=d30),
        ),
        quarantined_units=Sum('quantity_remaining', filter=Q(batch_status='quarantined')),
        expired_units=Sum('quantity_remaining', filter=Q(batch_status='expired')),
    )

    facilities = Facility.objects.order_by('facility_id')
    query_params = request.GET.copy()
    query_params.pop('page', None)

    context = {
        'active_nav': 'expiry_monitor',
        'page_title': 'Batch & Expiry Management',
        'page_subtitle': 'FEFO-ordered batch ledger, expiry risk windows, and quarantine exclusions.',
        'reference_date': reference_date,
        'page_obj': page_obj,
        'batch_rows': batch_rows,
        'total_count': paginator.count,
        'usable_units': summary_agg['usable_units'] or 0,
        'expiring_30d_units': summary_agg['expiring_30d_units'] or 0,
        'quarantined_units': summary_agg['quarantined_units'] or 0,
        'expired_units': summary_agg['expired_units'] or 0,
        'facilities': facilities,
        'search_query': search_query,
        'facility_filter': facility_filter,
        'status_filter': status_filter,
        'expiry_filter': expiry_filter,
        'query_string': query_params.urlencode(),
    }
    return render(request, 'inventory/expiry_monitor.html', context)
