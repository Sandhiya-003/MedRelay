from django.conf import settings
from django.db import models


class UserFacilityAccess(models.Model):
    """Maps non-superuser accounts to the facilities they are authorized to view."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='facility_accesses',
    )
    facility = models.ForeignKey(
        'facilities.Facility',
        on_delete=models.CASCADE,
        related_name='user_accesses',
    )
    granted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'facility'],
                name='uniq_user_facility_access',
            ),
        ]
        verbose_name_plural = 'user facility accesses'

    def __str__(self) -> str:
        return f'{self.user.username} -> {self.facility_id}'
