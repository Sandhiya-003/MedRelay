from django.db import models


class Facility(models.Model):
    """Healthcare facility participating in the MedRelay supply network."""

    class OperationalStatus(models.TextChoices):
        OPERATIONAL = 'operational', 'Operational'
        LIMITED_OPERATIONS = 'limited_operations', 'Limited Operations'

    facility_id = models.CharField(max_length=16, primary_key=True)
    facility_name = models.CharField(max_length=255)
    facility_type = models.CharField(max_length=100, db_index=True)
    city = models.CharField(max_length=100)
    district = models.CharField(max_length=100, db_index=True)
    state = models.CharField(max_length=100, default='Tamil Nadu')
    pincode = models.CharField(max_length=10)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    contact_person = models.CharField(max_length=150)
    operational_status = models.CharField(
        max_length=32,
        choices=OperationalStatus.choices,
        default=OperationalStatus.OPERATIONAL,
        db_index=True,
    )

    class Meta:
        ordering = ['facility_id']
        verbose_name_plural = 'facilities'

    def __str__(self) -> str:
        return f'{self.facility_id} - {self.facility_name}'
