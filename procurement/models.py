from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Supplier(models.Model):
    """Pharmaceutical supplier / distributor."""

    class SupplierStatus(models.TextChoices):
        ACTIVE = 'active', 'Active'
        PROBATION = 'probation', 'Probation'
        INACTIVE = 'inactive', 'Inactive'

    supplier_id = models.CharField(max_length=16, primary_key=True)
    supplier_name = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    average_lead_time_days = models.PositiveIntegerField()
    minimum_order_quantity = models.PositiveIntegerField()
    supplier_status = models.CharField(
        max_length=32,
        choices=SupplierStatus.choices,
        default=SupplierStatus.ACTIVE,
        db_index=True,
    )

    class Meta:
        ordering = ['supplier_id']

    def __str__(self) -> str:
        return f'{self.supplier_id} - {self.supplier_name}'


class ProcurementRecommendation(models.Model):
    """Data-driven procurement recommendation for unresolved facility-medicine shortages."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PROPOSED = 'proposed', 'Proposed'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        PO_CREATED = 'po_created', 'Purchase Order Created'
        CANCELLED = 'cancelled', 'Cancelled'

    class RiskLevel(models.TextChoices):
        CRITICAL = 'Critical', 'Critical'
        HIGH = 'High', 'High'
        MEDIUM = 'Medium', 'Medium'
        LOW = 'Low', 'Low'

    class ResolutionClass(models.TextChoices):
        REDISTRIBUTION_SUFFICIENT = 'redistribution_sufficient', 'Redistribution Sufficient'
        REDISTRIBUTION_PARTIAL = 'redistribution_partial', 'Redistribution Partially Sufficient'
        REDISTRIBUTION_UNAVAILABLE = 'redistribution_unavailable', 'Redistribution Unavailable'
        INCOMING_SUPPLY_SUFFICIENT = 'incoming_supply_sufficient', 'Incoming Supply Sufficient'
        INSUFFICIENT_FORECAST_DATA = 'insufficient_forecast_data', 'Insufficient Forecast Data'

    recommendation_id = models.CharField(max_length=24, primary_key=True)
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='procurement_recommendations',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='procurement_recommendations',
    )
    selected_supplier = models.ForeignKey(
        Supplier,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='procurement_recommendations',
    )
    reference_date = models.DateField()
    target_coverage_days = models.PositiveIntegerField(default=30)

    current_usable_stock = models.PositiveIntegerField()
    reserved_stock = models.PositiveIntegerField(default=0)
    safety_stock = models.PositiveIntegerField()
    forecasted_demand_lead_time = models.PositiveIntegerField(default=0)
    forecasted_demand_coverage = models.PositiveIntegerField(default=0)
    target_stock = models.PositiveIntegerField()
    confirmed_incoming_po_qty = models.PositiveIntegerField(default=0)
    redistribution_incoming_qty = models.PositiveIntegerField(default=0)
    redistribution_outgoing_qty = models.PositiveIntegerField(default=0)
    projected_stock_position = models.IntegerField()

    required_quantity = models.PositiveIntegerField()
    supplier_moq = models.PositiveIntegerField(default=0)
    recommended_order_quantity = models.PositiveIntegerField()

    estimated_unit_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    estimated_total_cost = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    expected_delivery_date = models.DateField(null=True, blank=True)

    risk_level = models.CharField(
        max_length=16,
        choices=RiskLevel.choices,
        db_index=True,
    )
    resolution_classification = models.CharField(
        max_length=40,
        choices=ResolutionClass.choices,
        db_index=True,
    )
    supplier_ranking_json = models.JSONField(default=list, blank=True)
    explanation = models.TextField()
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.PROPOSED,
        db_index=True,
    )

    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='reviewed_procurement_recs',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='approved_procurement_recs',
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', 'facility_id', 'medicine_id']
        indexes = [
            models.Index(fields=['status', 'risk_level'], name='proc_rec_st_risk_idx'),
            models.Index(fields=['facility', 'medicine', 'status'], name='proc_rec_fac_med_st_idx'),
        ]

    def __str__(self) -> str:
        return f'{self.recommendation_id}: {self.facility_id}/{self.medicine_id} ({self.recommended_order_quantity}) [{self.status}]'


class PurchaseOrder(models.Model):
    """Historical and open replenishment purchase orders."""

    class OrderStatus(models.TextChoices):
        COMPLETED = 'completed', 'Completed'
        DELAYED = 'delayed', 'Delayed'
        PARTIALLY_FULFILLED = 'partially_fulfilled', 'Partially Fulfilled'
        PENDING = 'pending', 'Pending'
        CANCELLED = 'cancelled', 'Cancelled'

    purchase_order_id = models.CharField(max_length=20, primary_key=True)
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='purchase_orders',
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name='purchase_orders',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='purchase_orders',
    )
    source_recommendation = models.OneToOneField(
        ProcurementRecommendation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='generated_purchase_order',
    )
    order_date = models.DateField(db_index=True)
    ordered_quantity = models.PositiveIntegerField()
    received_quantity = models.PositiveIntegerField(default=0)
    expected_delivery_date = models.DateField()
    actual_delivery_date = models.DateField(null=True, blank=True)
    order_status = models.CharField(
        max_length=32,
        choices=OrderStatus.choices,
        db_index=True,
    )
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    delay_days = models.IntegerField(default=0)

    class Meta:
        ordering = ['-order_date', 'purchase_order_id']
        indexes = [
            models.Index(fields=['facility', 'medicine', 'order_status'], name='po_fac_med_status_idx'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(received_quantity__lte=F('ordered_quantity')),
                name='po_received_lte_ordered',
            ),
            models.CheckConstraint(
                condition=Q(expected_delivery_date__gte=F('order_date')),
                name='po_expected_gte_order_date',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.purchase_order_id} ({self.facility_id} / {self.medicine_id})'

    @property
    def outstanding_quantity(self) -> int:
        return max(0, self.ordered_quantity - self.received_quantity)


class ProcurementAuditLog(models.Model):
    """Immutable audit log for procurement recommendation lifecycle events."""

    class EventType(models.TextChoices):
        GENERATED = 'generated', 'Recommendation Generated'
        REVIEWED = 'reviewed', 'Recommendation Reviewed'
        APPROVED = 'approved', 'Recommendation Approved'
        REJECTED = 'rejected', 'Recommendation Rejected'
        PO_CREATED = 'po_created', 'Purchase Order Created'
        CANCELLED = 'cancelled', 'Recommendation Cancelled'
        REVALIDATION_WARNING = 'revalidation_warning', 'Revalidation Warning'

    recommendation = models.ForeignKey(
        ProcurementRecommendation,
        on_delete=models.CASCADE,
        related_name='audit_logs',
    )
    event_type = models.CharField(max_length=40, choices=EventType.choices, db_index=True)
    previous_status = models.CharField(max_length=32, blank=True, default='')
    new_status = models.CharField(max_length=32)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='procurement_audit_logs',
    )
    notes = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self) -> str:
        return f'{self.recommendation_id} [{self.event_type}] {self.previous_status} -> {self.new_status}'
