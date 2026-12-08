from django.contrib import admin

from .models import Inventory, MedicineBatch


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = (
        'inventory_id',
        'facility',
        'medicine',
        'current_stock',
        'reserved_stock',
        'safety_stock',
        'reorder_level',
        'last_updated',
    )
    list_filter = ('facility', 'medicine__category')
    search_fields = ('inventory_id', 'facility__facility_name', 'medicine__medicine_name')
    raw_id_fields = ('facility', 'medicine')


@admin.register(MedicineBatch)
class MedicineBatchAdmin(admin.ModelAdmin):
    list_display = (
        'batch_id',
        'batch_number',
        'facility',
        'medicine',
        'quantity_remaining',
        'expiry_date',
        'batch_status',
    )
    list_filter = ('batch_status', 'facility', 'medicine__category')
    search_fields = ('batch_id', 'batch_number', 'medicine__medicine_name', 'facility__facility_name')
    raw_id_fields = ('facility', 'medicine', 'supplier', 'purchase_order')
