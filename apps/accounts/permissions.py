"""View decorators for staff access. Every staff view uses staff_required or org_admin_required."""
from __future__ import annotations

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import Http404
from django.shortcuts import redirect


def _is_tenant() -> bool:
    tenant = getattr(connection, "tenant", None)
    return tenant is not None and tenant.schema_name != "public"


def staff_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not _is_tenant():
            raise Http404
        if not request.user.is_authenticated:
            return redirect(f"/accounts/login/?next={request.get_full_path()}")
        return view(request, *args, **kwargs)

    return wrapper


def org_admin_required(view):
    @wraps(view)
    @staff_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_org_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


def can_see_candidate(user, org_candidate) -> bool:
    """ORG-04: HR sees all candidates or only their own."""
    from apps.org.models import OrgSettings

    if user.is_org_admin or OrgSettings.get_cached().hr_sees_all_candidates:
        return True
    return org_candidate.owner_id == user.pk


def visible_candidates(user, qs):
    from apps.org.models import OrgSettings

    if user.is_org_admin or OrgSettings.get_cached().hr_sees_all_candidates:
        return qs
    return qs.filter(owner=user)
