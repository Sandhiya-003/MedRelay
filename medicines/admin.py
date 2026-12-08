from django.contrib import admin

from .models import Medicine


@admin.register(Medicine)
class MedicineAdmin(admin.ModelAdmin):
    list_display = (
        'medicine_id',
        'medicine_name',
        'generic_name',
        'category',
        'dosage_form',
        'strength',
        'essential_medicine_flag',
    )
    list_filter = ('category', 'dosage_form', 'essential_medicine_flag')
    search_fields = ('medicine_id', 'medicine_name', 'generic_name', 'brand_name')
