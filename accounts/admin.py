from django.contrib import admin

from .models import UserFacilityAccess


@admin.register(UserFacilityAccess)
class UserFacilityAccessAdmin(admin.ModelAdmin):
    list_display = ('user', 'facility', 'granted_at')
    list_filter = ('facility',)
    search_fields = ('user__username', 'facility__facility_id', 'facility__facility_name')
    raw_id_fields = ('user', 'facility')
