"""Tenant operations with audit and Product Admin notification, shared by the internal API and the CLI.

The core provisioning logic lives in services.py; this layer adds:
- an audit row inside the tenant schema (actor_type "control" for the internal API, "system" for the CLI)
- a tenant_status event in control_outbox so the Product Admin learns about changes made locally
- support session creation (one-time entry token)
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django_tenants.utils import schema_context, schema_exists

from apps.core.security import hash_token, new_token
from apps.core.urls_util import tenant_url

from . import services
from .models import Client, ClientStatus, SupportSession

log = logging.getLogger("pramanix.tenancy")

SUPPORT_MIN_MINUTES = 5
SUPPORT_MAX_MINUTES = 240
SUPPORT_DEFAULT_MINUTES = 60


def audit_in_tenant(client: Client, action: str, detail: dict | None = None, *, actor_type: str = "control",
                    actor_email: str = "") -> None:
    """Write an audit row inside the client's schema. Never raises (audit must not break provisioning)."""
    if not schema_exists(client.schema_name):
        return
    try:
        from apps.audit.services import audit

        with schema_context(client.schema_name):
            audit(None, action, None, detail or {}, actor_type=actor_type, actor_email=actor_email,
                  entity_type="tenancy_client", entity_id=str(client.pk))
    except Exception:  # noqa: BLE001
        log.exception("audit failed for %s %s", client.slug, action)


def notify_status(client: Client) -> None:
    from apps.control_link.outbox import enqueue

    enqueue("tenant_status", tenant_snapshot(client))


def tenant_snapshot(client: Client) -> dict:
    def iso(dt):
        return dt.isoformat() if dt else None

    return {
        "slug": client.slug,
        "name": client.name,
        "control_tenant_id": str(client.control_tenant_id) if client.control_tenant_id else None,
        "schema_name": client.schema_name,
        "schema_exists": schema_exists(client.schema_name),
        "status": client.status,
        "plan_code": client.plan_code,
        "limits": client.limits,
        "schema_version": client.schema_version,
        "storage_bucket": client.storage_bucket,
        "domains": sorted(client.domains.values_list("domain", flat=True)),
        "created_on": iso(client.created_on),
        "activated_at": iso(client.activated_at),
        "suspended_at": iso(client.suspended_at),
        "closed_at": iso(client.closed_at),
        "drop_after": iso(client.drop_after),
    }


def provision(slug: str, name: str, *, actor_type: str = "control", **kwargs) -> services.CreateResult:
    result = services.create_client(slug, name, **kwargs)
    audit_in_tenant(result.client, "tenant.provisioned" if result.created else "tenant.provision_repeated",
                    {"plan_code": result.client.plan_code, "schema_version": result.schema_version},
                    actor_type=actor_type)
    notify_status(result.client)
    return result


def org_admin(slug: str, email: str, name: str, *, actor_type: str = "control") -> tuple[str, str | None]:
    user_id, raw = services.create_org_admin(slug, email, name)
    client = services.get_client(slug)
    audit_in_tenant(client, "tenant.org_admin_created" if raw else "tenant.org_admin_exists",
                    {"user_id": user_id}, actor_type=actor_type)
    return user_id, raw


def change_status(slug: str, status: str, *, actor_type: str = "control", reason: str = "") -> Client:
    if status not in (ClientStatus.ACTIVE, ClientStatus.SUSPENDED, ClientStatus.CLOSED):
        raise services.ProvisioningError(f"Unsupported status {status!r}")
    client = services.get_client(slug)
    if client.status == ClientStatus.CLOSED and status != ClientStatus.CLOSED:
        raise services.ProvisioningError(f"Tenant {slug} is closed")
    previous = client.status
    if previous != status:
        client = services.set_status(slug, status)
        if status == ClientStatus.CLOSED:
            from .tasks import export_tenant_task

            schema = client.schema_name
            transaction.on_commit(lambda: export_tenant_task.delay(schema, client.slug))
    audit_in_tenant(client, f"tenant.status.{status}", {"from": previous, "to": status, "reason": reason[:500]},
                    actor_type=actor_type)
    notify_status(client)
    return client


def change_plan(slug: str, plan_code: str, limits: dict, *, actor_type: str = "control") -> Client:
    client = services.set_plan(slug, plan_code, limits)
    audit_in_tenant(client, "tenant.plan_changed", {"plan_code": plan_code, "limits": limits},
                    actor_type=actor_type)
    notify_status(client)
    return client


def open_support_session(slug: str, *, admin_email: str, reason: str, minutes: int = SUPPORT_DEFAULT_MINUTES,
                         control_request_id=None) -> tuple[SupportSession, str, str]:
    """Return (session, raw_token, entry_url). The raw token is never stored and shown only once."""
    client = services.get_client(slug)
    if client.status != ClientStatus.ACTIVE:
        raise services.ProvisioningError(f"Tenant {slug} is not active")
    minutes = max(SUPPORT_MIN_MINUTES, min(int(minutes or SUPPORT_DEFAULT_MINUTES), SUPPORT_MAX_MINUTES))
    raw = new_token(32)
    now = timezone.now()
    session = SupportSession.objects.create(
        client=client, control_request_id=control_request_id, admin_email=admin_email.strip().lower()[:254],
        reason=reason.strip(), token_hash=hash_token(raw), starts_at=now, ends_at=now + timedelta(minutes=minutes))
    audit_in_tenant(client, "support.session_opened",
                    {"support_session_id": str(session.pk), "admin_email": session.admin_email,
                     "reason": session.reason[:500], "ends_at": session.ends_at.isoformat()},
                    actor_type="control", actor_email=session.admin_email)
    from django.urls import reverse

    path = reverse("support:enter", urlconf="pramanix.urls_tenant", kwargs={"token": raw})
    return session, raw, tenant_url(client.slug, path)


def revoke_support_session(session_id, *, actor_type: str = "control") -> SupportSession:
    session = SupportSession.objects.select_related("client").get(pk=session_id)
    if session.revoked_at is None:
        session.revoked_at = timezone.now()
        session.save(update_fields=["revoked_at", "updated_at"])
        audit_in_tenant(session.client, "support.session_revoked", {"support_session_id": str(session.pk)},
                        actor_type=actor_type, actor_email=session.admin_email)
    return session
