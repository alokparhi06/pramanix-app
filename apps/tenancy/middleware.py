"""Tenant-level request guards.

TenantStatusMiddleware     refuse requests for tenants that are not active (ACC-03);
                           runs right after TenantMainMiddleware.
SupportReadOnlyMiddleware  while a browser carries a support session, every non-GET request is refused (v2 doc 9).
"""
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.shortcuts import render

ALWAYS_ALLOWED_PREFIXES = ("/health", "/static/", "/internal/")


class TenantStatusMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = getattr(connection, "tenant", None)
        if (
            tenant is not None
            and tenant.schema_name != "public"
            and not request.path.startswith(ALWAYS_ALLOWED_PREFIXES)
            and getattr(tenant, "status", "active") != "active"
        ):
            return render(request, "errors/tenant_unavailable.html", {"tenant": tenant}, status=503)
        return self.get_response(request)


class SupportReadOnlyMiddleware:
    """Place after SessionMiddleware. Support mode is read-only across the whole tenant site."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .support import SAFE_METHODS, SESSION_KEY

        tenant = getattr(connection, "tenant", None)
        session = getattr(request, "session", None)
        if (
            tenant is not None
            and tenant.schema_name != "public"
            and session is not None
            and session.get(SESSION_KEY)
            and request.method not in SAFE_METHODS
        ):
            raise PermissionDenied("support_read_only")
        return self.get_response(request)
