from django.contrib import admin

from .models import Facility


@admin.register(Facility)
class FacilityAdmin(admin.ModelAdmin):
    list_display = ('facility_id', 'facility_name', 'facility_type', 'district', 'operational_status')
    list_filter = ('facility_type', 'operational_status', 'district')
    search_fields = ('facility_id', 'facility_name', 'city', 'district')
