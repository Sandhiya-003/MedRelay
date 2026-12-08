from django.conf import settings
from django.db import models
from django.db.models import F, Q


class TransportRoute(models.Model):
    """Directed inter-facility transport link for redistribution."""

    class TransportMode(models.TextChoices):
        ROAD_VAN = 'road_van', 'Road Van'
        ROAD_TRUCK = 'road_truck', 'Road Truck'
        REFRIGERATED_VAN = 'refrigerated_van', 'Refrigerated Van'
        REFRIGERATED_TRUCK = 'refrigerated_truck', 'Refrigerated Truck'

    class RouteStatus(models.TextChoices):
        ACTIVE = 'active', 'Active'
        LIMITED = 'limited', 'Limited'
        SUSPENDED = 'suspended', 'Suspended'

    route_id = models.CharField(max_length=16, primary_key=True)
    source_facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='outbound_routes',
    )
    destination_facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='inbound_routes',
    )
    distance_km = models.DecimalField(max_digits=8, decimal_places=2)
    estimated_transport_hours = models.DecimalField(max_digits=6, decimal_places=2)
    transport_cost = models.DecimalField(max_digits=12, decimal_places=2)
    transport_mode = models.CharField(max_length=32, choices=TransportMode.choices)
    route_status = models.CharField(
        max_length=20,
        choices=RouteStatus.choices,
        db_index=True,
    )

    class Meta:
        ordering = ['route_id']
        constraints = [
            models.UniqueConstraint(
                fields=['source_facility', 'destination_facility'],
                name='uniq_route_src_dest',
            ),
            models.CheckConstraint(
                condition=~Q(source_facility=F('destination_facility')),
                name='route_src_ne_dest',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.route_id}: {self.source_facility_id} -> {self.destination_facility_id}'


class RedistributionProposal(models.Model):
    """Decision-support recommendation to transfer surplus stock to a shortage facility."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PROPOSED = 'proposed', 'Proposed'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        DISPATCHED = 'dispatched', 'Dispatched'
        RECEIVED = 'received', 'Received'
        CANCELLED = 'cancelled', 'Cancelled'

    class Priority(models.TextChoices):
        CRITICAL = 'Critical', 'Critical'
        HIGH = 'High', 'High'
        MEDIUM = 'Medium', 'Medium'
        LOW = 'Low', 'Low'

    proposal_id = models.CharField(max_length=24, primary_key=True)
    source_facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='outbound_proposals',
    )
    destination_facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='inbound_proposals',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='redistribution_proposals',
    )
    route = models.ForeignKey(
        TransportRoute,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='proposals',
    )
    reference_date = models.DateField()

    donor_usable_stock = models.PositiveIntegerField()
    donor_projected_demand = models.PositiveIntegerField()
    donor_safety_stock = models.PositiveIntegerField()
    donor_transferable_surplus = models.PositiveIntegerField()

    recipient_available_stock = models.PositiveIntegerField()
    recipient_shortage_quantity = models.PositiveIntegerField()
    recipient_stockout_date = models.DateField(null=True, blank=True)
    recipient_shortage_severity = models.CharField(max_length=16)

    proposed_quantity = models.PositiveIntegerField()
    estimated_transport_hours = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    estimated_lead_time_days = models.PositiveIntegerField(default=1)
    estimated_arrival_date = models.DateField()
    estimated_transport_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    arrives_before_stockout = models.BooleanField(default=True)

    recommendation_priority = models.CharField(
        max_length=16,
        choices=Priority.choices,
        db_index=True,
    )
    priority_score = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    explanation = models.TextField()
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PROPOSED,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='approved_proposals',
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='dispatched_proposals',
    )
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='received_proposals',
    )
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-priority_score', 'estimated_arrival_date', 'proposal_id']
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_facility=F('destination_facility')),
                name='proposal_src_ne_dest',
            ),
            models.CheckConstraint(
                condition=Q(proposed_quantity__gt=0),
                name='proposal_qty_gt_zero',
            ),
        ]
        indexes = [
            models.Index(
                fields=['status', 'recommendation_priority', '-priority_score'],
                name='prop_status_prio_idx',
            ),
            models.Index(
                fields=['source_facility', 'destination_facility', 'medicine', 'status'],
                name='prop_src_dst_med_st_idx',
            ),
        ]

    def __str__(self) -> str:
        return (
            f'{self.proposal_id}: {self.source_facility_id} -> {self.destination_facility_id} '
            f'({self.medicine_id} x {self.proposed_quantity}) [{self.status}]'
        )


class RedistributionProposalItem(models.Model):
    """Batch-level FEFO allocation line item for a RedistributionProposal."""

    proposal = models.ForeignKey(
        RedistributionProposal,
        on_delete=models.CASCADE,
        related_name='items',
    )
    source_batch = models.ForeignKey(
        'inventory.MedicineBatch',
        on_delete=models.PROTECT,
        related_name='redistribution_items',
    )
    proposed_quantity = models.PositiveIntegerField()
    batch_number_snapshot = models.CharField(max_length=64)
    expiry_date_snapshot = models.DateField()
    expected_arrival_date = models.DateField()
    remaining_shelf_life_days = models.IntegerField()
    destination_batch = models.ForeignKey(
        'inventory.MedicineBatch',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='received_from_items',
    )

    class Meta:
        ordering = ['expiry_date_snapshot', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['proposal', 'source_batch'],
                name='uniq_proposal_source_batch',
            ),
            models.CheckConstraint(
                condition=Q(proposed_quantity__gt=0),
                name='prop_item_qty_gt_zero',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.proposal_id} · {self.batch_number_snapshot} x {self.proposed_quantity}'


class RedistributionAuditLog(models.Model):
    """Immutable audit trail for redistribution proposal lifecycle events."""

    class EventType(models.TextChoices):
        GENERATED = 'generated', 'Proposal Generated'
        APPROVED = 'approved', 'Proposal Approved'
        REJECTED = 'rejected', 'Proposal Rejected'
        DISPATCHED = 'dispatched', 'Transfer Dispatched'
        RECEIVED = 'received', 'Transfer Received'
        CANCELLED = 'cancelled', 'Transfer Cancelled'

    proposal = models.ForeignKey(
        RedistributionProposal,
        on_delete=models.CASCADE,
        related_name='audit_logs',
    )
    event_type = models.CharField(max_length=32, choices=EventType.choices, db_index=True)
    previous_status = models.CharField(max_length=16, blank=True, default='')
    new_status = models.CharField(max_length=16)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='redistribution_audit_logs',
    )
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self) -> str:
        return f'{self.proposal_id} [{self.event_type}] {self.previous_status} -> {self.new_status}'
