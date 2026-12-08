from django.contrib import admin

from .models import ProcurementAuditLog, ProcurementRecommendation, PurchaseOrder, Supplier


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = (
        'supplier_id',
        'supplier_name',
        'city',
        'average_lead_time_days',
        'minimum_order_quantity',
        'supplier_status',
    )
    list_filter = ('supplier_status', 'state')
    search_fields = ('supplier_id', 'supplier_name', 'city')


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = (
        'purchase_order_id',
        'facility',
        'supplier',
        'medicine',
        'order_date',
        'ordered_quantity',
        'received_quantity',
        'order_status',
        'source_recommendation',
    )
    list_filter = ('order_status', 'facility', 'supplier')
    search_fields = ('purchase_order_id', 'medicine__medicine_name', 'facility__facility_name')
    raw_id_fields = ('facility', 'supplier', 'medicine', 'source_recommendation')


@admin.register(ProcurementRecommendation)
class ProcurementRecommendationAdmin(admin.ModelAdmin):
    list_display = (
        'recommendation_id',
        'facility',
        'medicine',
        'selected_supplier',
        'required_quantity',
        'recommended_order_quantity',
        'estimated_total_cost',
        'risk_level',
        'resolution_classification',
        'status',
    )
    list_filter = ('status', 'risk_level', 'resolution_classification', 'facility')
    search_fields = ('recommendation_id', 'facility__facility_name', 'medicine__medicine_name')
    raw_id_fields = ('facility', 'medicine', 'selected_supplier')


@admin.register(ProcurementAuditLog)
class ProcurementAuditLogAdmin(admin.ModelAdmin):
    list_display = ('recommendation', 'event_type', 'previous_status', 'new_status', 'actor', 'created_at')
    list_filter = ('event_type', 'new_status')
    raw_id_fields = ('recommendation', 'actor')
