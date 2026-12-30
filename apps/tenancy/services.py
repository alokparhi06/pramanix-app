"""Tenant lifecycle inside this install (v2 doc 8). Every step is idempotent by slug.

create_client  -> tenancy_client + tenancy_domain rows, schema + tenant migrations, bucket, default settings
create_org_admin -> first Org Admin with a one-time temporary password
suspend / reactivate / close / set_plan
Used by the internal API (/internal/v1/), management commands and tests.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone
from django_tenants.utils import schema_context, schema_exists

from apps.core.storage import TenantStorage, bucket_for_slug

from .models import Client, ClientStatus, Domain

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}[a-z0-9]$")
RESERVED_SLUGS = {"www", "app", "api", "admin", "verify", "public", "internal", "static", "mail", "support",
                  "pramanix", "status", "help", "docs", "test"}
CLOSE_GRACE_DAYS = 30


class ProvisioningError(Exception):
    pass


def validate_slug(slug: str) -> str:
    slug = (slug or "").strip().lower()
    if not SLUG_RE.match(slug) or slug in RESERVED_SLUGS or "--" in slug:
        raise ProvisioningError(f"Invalid or reserved slug: {slug!r}")
    return slug


def schema_for_slug(slug: str) -> str:
    return "t_" + slug.replace("-", "_")


def domain_for_slug(slug: str) -> str:
    return f"{slug}.{settings.PRAMANIX_BASE_DOMAIN}"


def ensure_public_client() -> Client:
    """The django-tenants 'public' row plus install-wide hosts (candidate and verify domains)."""
    client, _ = Client.objects.get_or_create(
        schema_name="public", defaults={"slug": "public", "name": "Pramanix install", "status": ClientStatus.ACTIVE})
    for host in {settings.PRAMANIX_CANDIDATE_HOST, settings.PRAMANIX_VERIFY_HOST}:
        if host and not Domain.objects.filter(domain=host).exists():
            Domain.objects.create(domain=host, tenant=client, is_primary=not client.domains.exists())
    return client


@dataclass
class CreateResult:
    client: Client
    created: bool
    schema_version: str


def _latest_schema_version() -> str:
    from django.db.migrations.loader import MigrationLoader

    loader = MigrationLoader(None, ignore_no_migrations=True)
    leaves = sorted(f"{app}.{name}" for app, name in loader.graph.leaf_nodes()
                    if app in {"accounts", "org", "hiring", "assessments", "testing", "ai", "audit"})
    return ";".join(leaves)[:50] or settings.APP_VERSION


def seed_defaults(client: Client, default_language: str = "en") -> None:
    from apps.org.models import LlmConfig, OrgSettings

    with schema_context(client.schema_name):
        org = OrgSettings.get_solo()
        if not org.display_name:
            org.display_name = client.name
            org.default_language = default_language or "en"
            lang = org.default_language
            org.enabled_languages = [lang] if lang == "en" else [lang, "en"]
            org.save()
        LlmConfig.get_solo()


def create_client(slug: str, name: str, *, control_tenant_id=None, plan_code: str = "", limits: dict | None = None,
                  default_language: str = "en", extra_domains: list[str] | None = None) -> CreateResult:
    slug = validate_slug(slug)
    schema = schema_for_slug(slug)
    with transaction.atomic():
        client = Client.objects.select_for_update().filter(slug=slug).first()
        created = client is None
        if client is None:
            client = Client.objects.create(
                schema_name=schema, slug=slug, name=name, control_tenant_id=control_tenant_id,
                plan_code=plan_code, limits=limits or {}, status=ClientStatus.PROVISIONING,
                storage_bucket=bucket_for_slug(slug))
        elif client.status == ClientStatus.CLOSED:
            raise ProvisioningError(f"Tenant {slug} is closed")
    for d in [domain_for_slug(slug), *(extra_domains or [])]:
        Domain.objects.get_or_create(domain=d, defaults={"tenant": client, "is_primary": d == domain_for_slug(slug)})
    try:
        if not schema_exists(client.schema_name):
            client.create_schema(check_if_exists=True, verbosity=0)
        else:
            call_command("migrate_schemas", schema_name=client.schema_name, interactive=False, verbosity=0)
        TenantStorage(client.storage_bucket).ensure_bucket()
        seed_defaults(client, default_language)
    except Exception:
        client.status = ClientStatus.FAILED
        client.save(update_fields=["status", "updated_at"])
        raise
    client.schema_version = _latest_schema_version()
    if client.status in (ClientStatus.PROVISIONING, ClientStatus.FAILED):
        client.status = ClientStatus.ACTIVE
        client.activated_at = timezone.now()
    client.save()
    return CreateResult(client=client, created=created, schema_version=client.schema_version)


def get_client(slug: str) -> Client:
    client = Client.objects.exclude(schema_name="public").filter(slug=slug).first()
    if client is None:
        raise ProvisioningError(f"Unknown tenant {slug}")
    return client


def create_org_admin(slug: str, email: str, name: str) -> tuple[str, str | None]:
    """Return (user_id, temp_password). temp_password is None when the user already existed (idempotent)."""
    from apps.accounts.models import Role, User
    from apps.accounts.services import create_user_with_temp_password

    client = get_client(slug)
    with schema_context(client.schema_name):
        existing = User.objects.filter(email__iexact=email).first()
        if existing:
            return str(existing.pk), None
        user, raw = create_user_with_temp_password(email, name, Role.ORG_ADMIN)
        return str(user.pk), raw


def set_status(slug: str, status: str) -> Client:
    client = get_client(slug)
    now = timezone.now()
    if status == ClientStatus.SUSPENDED:
        client.suspended_at = now
    elif status == ClientStatus.ACTIVE:
        client.suspended_at = None
    elif status == ClientStatus.CLOSED:
        client.closed_at = now
        client.drop_after = now + timedelta(days=CLOSE_GRACE_DAYS)
    client.status = status
    client.save()
    _sync_index_on_status(client)
    return client


def _sync_index_on_status(client: Client) -> None:
    """Closing a tenant disables its public share links."""
    if client.status == ClientStatus.CLOSED:
        from apps.sharing.models import ReportShare

        ReportShare.objects.filter(client=client, enabled=True).update(
            enabled=False, revoked_at=timezone.now(), revoked_reason="tenant_closed")


def set_plan(slug: str, plan_code: str, limits: dict) -> Client:
    client = get_client(slug)
    client.plan_code = plan_code
    client.limits = limits or {}
    client.save(update_fields=["plan_code", "limits", "updated_at"])
    return client


def drop_closed_schemas(now=None) -> list[str]:
    """Called by a nightly job: drop schemas whose grace period has ended."""
    now = now or timezone.now()
    dropped = []
    for client in Client.objects.filter(status=ClientStatus.CLOSED, drop_after__lte=now):
        with connection.cursor() as cur:
            cur.execute(f'DROP SCHEMA IF EXISTS "{client.schema_name}" CASCADE')
        dropped.append(client.slug)
    return dropped
