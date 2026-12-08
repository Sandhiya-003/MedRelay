from django.contrib import admin

from .models import AIExplanationRecord


@admin.register(AIExplanationRecord)
class AIExplanationRecordAdmin(admin.ModelAdmin):
    list_display = (
        'explanation_type',
        'target_key',
        'provider',
        'model_name',
        'status',
        'reference_date',
        'generated_at',
    )
    list_filter = ('explanation_type', 'status', 'provider')
    search_fields = ('target_key', 'summary')
