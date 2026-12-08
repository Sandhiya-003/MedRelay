from django.contrib import admin

from .models import (
    RedistributionAuditLog,
    RedistributionProposal,
    RedistributionProposalItem,
    TransportRoute,
)


@admin.register(TransportRoute)
class TransportRouteAdmin(admin.ModelAdmin):
    list_display = (
        'route_id',
        'source_facility',
        'destination_facility',
        'distance_km',
        'estimated_transport_hours',
        'transport_mode',
        'route_status',
    )
    list_filter = ('route_status', 'transport_mode')
    search_fields = ('route_id', 'source_facility__facility_name', 'destination_facility__facility_name')
    raw_id_fields = ('source_facility', 'destination_facility')


class RedistributionProposalItemInline(admin.TabularInline):
    model = RedistributionProposalItem
    extra = 0
    raw_id_fields = ('source_batch', 'destination_batch')


@admin.register(RedistributionProposal)
class RedistributionProposalAdmin(admin.ModelAdmin):
    list_display = (
        'proposal_id',
        'source_facility',
        'destination_facility',
        'medicine',
        'proposed_quantity',
        'estimated_arrival_date',
        'recommendation_priority',
        'status',
    )
    list_filter = ('status', 'recommendation_priority', 'arrives_before_stockout')
    search_fields = ('proposal_id', 'source_facility__facility_name', 'destination_facility__facility_name', 'medicine__medicine_name')
    raw_id_fields = ('source_facility', 'destination_facility', 'medicine', 'route')
    inlines = [RedistributionProposalItemInline]


@admin.register(RedistributionAuditLog)
class RedistributionAuditLogAdmin(admin.ModelAdmin):
    list_display = ('proposal', 'event_type', 'previous_status', 'new_status', 'actor', 'created_at')
    list_filter = ('event_type', 'new_status')
    raw_id_fields = ('proposal', 'actor')
