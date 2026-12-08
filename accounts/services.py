from django.core.exceptions import PermissionDenied

from accounts.models import UserFacilityAccess
from facilities.models import Facility


def get_authorized_facility_ids(user) -> set[str]:
    """Return the set of facility_ids the given user is authorized to access.

    Superusers have network-wide access. Non-superusers are restricted to
    explicitly granted UserFacilityAccess records (fail-closed if none assigned).
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return set()
    if getattr(user, 'is_superuser', False):
        return set(Facility.objects.values_list('facility_id', flat=True))
    return set(
        UserFacilityAccess.objects.filter(user=user).values_list('facility_id', flat=True)
    )


def enforce_facility_access(request, *facility_ids: str) -> None:
    """Raise PermissionDenied if an authenticated non-superuser lacks access to all given facilities."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated or user.is_superuser:
        return
    auth_ids = get_authorized_facility_ids(user)
    if not any(fid in auth_ids for fid in facility_ids if fid):
        raise PermissionDenied('You are not authorized to access records for this facility.')


def scope_queryset_to_user_facilities(request, queryset, *, field_name: str = 'facility_id'):
    """Restrict facility-scoped querysets for authenticated non-superusers."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated or user.is_superuser:
        return queryset
    auth_ids = get_authorized_facility_ids(user)
    return queryset.filter(**{f'{field_name}__in': auth_ids})
