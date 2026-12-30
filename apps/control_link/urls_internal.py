"""Internal API v1 (Product Admin -> install). Mounted at /internal/v1/ on install-wide hosts."""
from django.urls import path

from . import views_internal as v

app_name = "internal"

urlpatterns = [
    path("tenants", v.tenants_create, name="tenants"),
    path("tenants/<slug:slug>", v.tenant_detail, name="tenant_detail"),
    path("tenants/<slug:slug>/org-admin", v.tenant_org_admin, name="tenant_org_admin"),
    path("tenants/<slug:slug>/suspend", v.tenant_suspend, name="tenant_suspend"),
    path("tenants/<slug:slug>/reactivate", v.tenant_reactivate, name="tenant_reactivate"),
    path("tenants/<slug:slug>/close", v.tenant_close, name="tenant_close"),
    path("tenants/<slug:slug>/plan", v.tenant_plan, name="tenant_plan"),
    path("support-access", v.support_access, name="support_access"),
    path("support-access/<uuid:session_id>/revoke", v.support_revoke, name="support_revoke"),
]
