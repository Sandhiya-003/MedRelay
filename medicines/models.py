from django.db import models


class Medicine(models.Model):
    """Standardized medicine master catalog entry."""

    medicine_id = models.CharField(max_length=16, primary_key=True)
    medicine_name = models.CharField(max_length=255, db_index=True)
    generic_name = models.CharField(max_length=255, db_index=True)
    brand_name = models.CharField(max_length=150, blank=True, default='')
    category = models.CharField(max_length=100, db_index=True)
    dosage_form = models.CharField(max_length=50, db_index=True)
    strength = models.CharField(max_length=100)
    unit_of_measure = models.CharField(max_length=50)
    storage_requirement = models.CharField(max_length=255)
    essential_medicine_flag = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ['medicine_id']
        indexes = [
            models.Index(fields=['category', 'dosage_form'], name='med_cat_form_idx'),
        ]

    def __str__(self) -> str:
        return f'{self.medicine_id} - {self.medicine_name}'
