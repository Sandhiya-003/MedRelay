from datetime import date

from django.db import models
from django.db.models import F, Q


class Inventory(models.Model):
    """Facility-medicine stock snapshot and threshold levels."""

    inventory_id = models.CharField(max_length=20, primary_key=True)
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='inventory_records',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='inventory_records',
    )
    current_stock = models.PositiveIntegerField(default=0)
    reserved_stock = models.PositiveIntegerField(default=0)
    minimum_stock_level = models.PositiveIntegerField(default=0)
    safety_stock = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=0)
    last_updated = models.DateField()
    quarantined_stock = models.PositiveIntegerField(default=0)
    expired_stock_pending_disposal = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['facility_id', 'medicine_id']
        verbose_name_plural = 'inventory records'
        constraints = [
            models.UniqueConstraint(
                fields=['facility', 'medicine'],
                name='uniq_inventory_facility_medicine',
            ),
            models.CheckConstraint(
                condition=Q(reserved_stock__lte=F('current_stock')),
                name='inv_reserved_lte_current',
            ),
        ]
        indexes = [
            models.Index(fields=['facility', 'medicine'], name='inv_fac_med_idx'),
            models.Index(fields=['current_stock'], name='inv_current_stock_idx'),
        ]

    def __str__(self) -> str:
        return f'{self.inventory_id} ({self.facility_id} / {self.medicine_id})'

    @property
    def available_stock(self) -> int:
        """Usable stock available for issue or transfer (current_stock - reserved_stock)."""
        return max(0, self.current_stock - self.reserved_stock)

    @property
    def stock_status(self) -> str:
        """Classify stock posture from available_stock, safety_stock, and reorder_level.

        Classification rules (deterministic, threshold-based):
        - Critical: available_stock == 0 or available_stock < safety_stock
        - Low: safety_stock <= available_stock <= reorder_level
        - Adequate: reorder_level < available_stock <= max(reorder_level * 2, minimum_stock_level * 2)
        - Surplus: available_stock > max(reorder_level * 2, minimum_stock_level * 2)
        """
        avail = self.available_stock
        if avail == 0 or avail < self.safety_stock:
            return 'Critical'
        if avail <= self.reorder_level:
            return 'Low'
        surplus_threshold = max(self.reorder_level * 2, self.minimum_stock_level * 2)
        if avail > surplus_threshold and surplus_threshold > 0:
            return 'Surplus'
        return 'Adequate'


class MedicineBatch(models.Model):
    """Batch-level medicine stock with expiry and quarantine tracking."""

    class BatchStatus(models.TextChoices):
        ACTIVE = 'active', 'Active'
        EXPIRED = 'expired', 'Expired'
        QUARANTINED = 'quarantined', 'Quarantined'
        DEPLETED = 'depleted', 'Depleted'

    batch_id = models.CharField(max_length=20, primary_key=True)
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.PROTECT,
        related_name='batches',
    )
    medicine = models.ForeignKey(
        'medicines.Medicine',
        on_delete=models.PROTECT,
        related_name='batches',
    )
    batch_number = models.CharField(max_length=64, unique=True)
    quantity_received = models.PositiveIntegerField()
    quantity_remaining = models.PositiveIntegerField()
    manufacturing_date = models.DateField()
    expiry_date = models.DateField(db_index=True)
    received_date = models.DateField()
    supplier = models.ForeignKey(
        'procurement.Supplier',
        on_delete=models.PROTECT,
        related_name='batches',
    )
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2)
    batch_status = models.CharField(
        max_length=20,
        choices=BatchStatus.choices,
        db_index=True,
    )
    quarantine_reason = models.CharField(max_length=255, blank=True, default='')
    purchase_order = models.ForeignKey(
        'procurement.PurchaseOrder',
        on_delete=models.PROTECT,
        related_name='batches',
    )

    class Meta:
        ordering = ['expiry_date', 'batch_id']
        verbose_name_plural = 'medicine batches'
        indexes = [
            models.Index(
                fields=['facility', 'medicine', 'batch_status', 'expiry_date'],
                name='batch_fefo_idx',
            ),
            models.Index(fields=['batch_status', 'expiry_date'], name='batch_status_exp_idx'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity_remaining__lte=F('quantity_received')),
                name='batch_rem_lte_received',
            ),
            models.CheckConstraint(
                condition=Q(expiry_date__gt=F('manufacturing_date')),
                name='batch_exp_gt_mfg',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.batch_number} ({self.medicine_id} @ {self.facility_id})'

    def days_until_expiry(self, reference_date: date) -> int:
        return (self.expiry_date - reference_date).days

    def get_expiry_classification(self, reference_date: date) -> str:
        """Classify batch expiry relative to the configured reference date."""
        days = self.days_until_expiry(reference_date)
        if self.batch_status == self.BatchStatus.EXPIRED or days < 0:
            return 'Expired'
        if days <= 30:
            return 'Expiring within 30 days'
        if days <= 60:
            return 'Expiring within 60 days'
        if days <= 90:
            return 'Expiring within 90 days'
        return 'Safe'
