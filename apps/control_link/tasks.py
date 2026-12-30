"""Install -> Product Admin link (v2 doc 8): heartbeat, catalog pull, outbox delivery, usage.

Every HTTP call is signed (apps.control_link.signing) and skipped quietly when CONTROL_API_URL is empty.
Scheduled in pramanix/celery.py.
"""
from __future__ import annotations

import logging
import shutil
from datetime import timedelta
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_tenants.utils import schema_context, schema_exists

from . import client
from .models import ControlOutbox, OutboxType

log = logging.getLogger("pramanix.control_link")

CATALOG_KINDS = ("skills", "prompts", "settings", "plans")
OUTBOX_BATCH = 100
OUTBOX_MAX_BACKOFF_SECONDS = 6 * 3600
OUTBOX_ENDPOINTS = {
    OutboxType.USAGE: "/api/usage",
    OutboxType.HEARTBEAT: "/api/heartbeat",
    OutboxType.ALIAS_PENDING: "/api/aliases",
    OutboxType.TENANT_STATUS: "/api/tenant-status",
}


# --------------------------------------------------------------------------- heartbeat
def queue_depth() -> int:
    if settings.CELERY_TASK_ALWAYS_EAGER or not settings.REDIS_URL:
        return 0
    try:
        import redis

        return int(redis.Redis.from_url(settings.REDIS_URL).llen("celery"))
    except Exception:  # noqa: BLE001
        log.warning("could not read queue depth", exc_info=True)
        return -1


def disk_used_pct(path: str | Path | None = None) -> float:
    target = Path(path or settings.MEDIA_ROOT)
    while not target.exists() and target != target.parent:
        target = target.parent
    usage = shutil.disk_usage(target)
    return round(usage.used * 100.0 / usage.total, 1) if usage.total else 0.0


def heartbeat_payload() -> dict:
    from apps.tenancy.models import Client, ClientStatus
    from apps.tenancy.services import _latest_schema_version

    tenants, ok, failed = [], 0, []
    for c in Client.objects.exclude(schema_name="public").order_by("slug"):
        healthy = c.status != ClientStatus.FAILED and (c.status == ClientStatus.CLOSED or schema_exists(c.schema_name))
        if c.status == ClientStatus.ACTIVE and healthy:
            ok += 1
        elif not healthy:
            failed.append(c.slug)
        tenants.append({"slug": c.slug, "status": c.status, "schema_version": c.schema_version,
                        "control_tenant_id": str(c.control_tenant_id) if c.control_tenant_id else None})
    return {
        "install_id": settings.PRAMANIX_INSTALL_ID,
        "app_version": settings.APP_VERSION,
        "schema_version": _latest_schema_version(),
        "tenants_ok": ok,
        "tenants_failed": len(failed),
        "failed_slugs": failed,
        "tenants": tenants,
        "queue_depth": queue_depth(),
        "disk_used_pct": disk_used_pct(),
        "sent_at": timezone.now().isoformat(),
    }


@shared_task(name="control_link.send_heartbeat")
def send_heartbeat() -> dict | None:
    if not client.is_configured():
        log.info("heartbeat skipped: CONTROL_API_URL not set")
        return None
    payload = heartbeat_payload()
    try:
        client.request("POST", "/api/heartbeat", payload=payload)
    except client.ControlApiError as exc:
        log.warning("heartbeat failed: %s", exc)
        return None
    return payload


# --------------------------------------------------------------------------- catalog
def _current_versions() -> dict[str, int]:
    from apps.catalog.models import CatalogVersion

    have = dict(CatalogVersion.objects.values_list("kind", "version"))
    return {k: int(have.get(k, 0)) for k in CATALOG_KINDS}


def _apply_skills(items: list, version: int) -> None:
    from apps.catalog.models import CatalogSkill, CatalogSkillAlias

    for item in items:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        skill, _ = CatalogSkill.objects.update_or_create(
            name=name, defaults={"category": str(item.get("category") or "")[:100],
                                 "is_active": bool(item.get("is_active", True)) and not item.get("deleted"),
                                 "catalog_version": version})
        for alias in item.get("aliases") or []:
            alias_name = str(alias.get("alias") if isinstance(alias, dict) else alias).strip()
            if alias_name:
                CatalogSkillAlias.objects.update_or_create(
                    alias=alias_name, defaults={"skill": skill, "status": "approved", "catalog_version": version})
    for item in items:
        for alias in item.get("removed_aliases") or []:
            CatalogSkillAlias.objects.filter(alias=str(alias)).delete()


def _apply_prompts(items: list, version: int) -> None:
    from apps.catalog.models import CatalogPrompt

    for item in items:
        feature, pversion = str(item.get("feature") or ""), item.get("version")
        if not feature or pversion is None:
            continue
        is_active = bool(item.get("is_active", True))
        if is_active:
            CatalogPrompt.objects.filter(feature=feature, is_active=True).exclude(version=pversion).update(
                is_active=False)
        tier = item.get("model_tier") if item.get("model_tier") in ("nano", "gen") else "nano"
        CatalogPrompt.objects.update_or_create(
            feature=feature, version=int(pversion),
            defaults={"system_prompt": item.get("system_prompt") or "",
                      "user_template": item.get("user_template") or "",
                      "json_schema": item.get("json_schema") or {}, "model_tier": tier, "is_active": is_active,
                      "catalog_version": version})


def _apply_settings(items: list, version: int) -> None:
    from apps.catalog.models import CatalogSetting

    for item in items:
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        if item.get("deleted"):
            CatalogSetting.objects.filter(key=key).delete()
        else:
            CatalogSetting.objects.update_or_create(key=key[:100], defaults={"value": item.get("value"),
                                                                             "version": version})


def _apply_plans(items: list, version: int) -> None:
    from apps.catalog.models import CatalogPlan

    for item in items:
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        CatalogPlan.objects.update_or_create(code=code[:50], defaults={
            "name": str(item.get("name") or code)[:100],
            "hr_seats": item.get("hr_seats"),
            "assessments_per_month": item.get("assessments_per_month"),
            "ai_tokens_per_month": item.get("ai_tokens_per_month"),
            "coding_enabled": bool(item.get("coding_enabled", True)),
            "proctoring_layers_allowed": item.get("proctoring_layers_allowed") or [],
            "is_active": bool(item.get("is_active", True)) and not item.get("deleted"),
            "catalog_version": version,
        })


APPLIERS = {"skills": _apply_skills, "prompts": _apply_prompts, "settings": _apply_settings, "plans": _apply_plans}


def apply_catalog(data: dict) -> dict[str, int]:
    """Upsert a /api/catalog answer. Each kind is applied atomically; returns {kind: new_version} for applied kinds.

    Shape: {"skills": {"version": 7, "items": [{"name", "category", "is_active", "aliases": [..]}]},
            "prompts": {"version": 3, "items": [{"feature", "version", "system_prompt", "user_template",
                                                  "json_schema", "model_tier", "is_active"}]},
            "settings": {"version": 2, "items": [{"key", "value"}]},
            "plans": {"version": 4, "items": [{"code", "name", "hr_seats", ...}]}}
    """
    from apps.catalog.models import CatalogVersion

    have = _current_versions()
    applied = {}
    for kind in CATALOG_KINDS:
        block = (data or {}).get(kind)
        if not isinstance(block, dict):
            continue
        try:
            version = int(block.get("version") or 0)
        except (TypeError, ValueError):
            continue
        if version <= have[kind]:
            continue
        with transaction.atomic():
            APPLIERS[kind](list(block.get("items") or []), version)
            CatalogVersion.objects.update_or_create(kind=kind, defaults={"version": version,
                                                                         "synced_at": timezone.now()})
        applied[kind] = version
    return applied


@shared_task(name="control_link.sync_catalog")
def sync_catalog() -> dict | None:
    if not client.is_configured():
        log.info("catalog sync skipped: CONTROL_API_URL not set")
        return None
    since = ",".join(f"{k}:{v}" for k, v in _current_versions().items())
    try:
        data = client.request("GET", "/api/catalog", params={"since": since})
    except client.ControlApiError as exc:
        log.warning("catalog sync failed: %s", exc)
        return None
    applied = apply_catalog(data or {})
    if applied:
        log.info("catalog updated: %s", applied)
    return applied


# --------------------------------------------------------------------------- outbox
def backoff_seconds(attempts: int) -> int:
    return min(60 * (2 ** max(attempts - 1, 0)), OUTBOX_MAX_BACKOFF_SECONDS)


def _due(row: ControlOutbox, now) -> bool:
    return row.attempts == 0 or row.updated_at + timedelta(seconds=backoff_seconds(row.attempts)) <= now


@shared_task(name="control_link.flush_outbox")
def flush_outbox() -> int:
    """Deliver unsent events oldest first; failures back off exponentially (1 min doubling, max 6 h)."""
    if not client.is_configured():
        log.info("outbox flush skipped: CONTROL_API_URL not set")
        return 0
    now = timezone.now()
    sent = 0
    ids = list(ControlOutbox.objects.filter(sent_at__isnull=True).order_by("created_at")
               .values_list("pk", flat=True)[: OUTBOX_BATCH * 5])
    for pk in ids:
        if sent >= OUTBOX_BATCH:
            break
        with transaction.atomic():
            row = ControlOutbox.objects.select_for_update(skip_locked=True).filter(pk=pk, sent_at__isnull=True).first()
            if row is None or not _due(row, now):
                continue
            body = {"event_id": str(row.event_id), "type": row.type, "install_id": settings.PRAMANIX_INSTALL_ID,
                    "created_at": row.created_at.isoformat(), "payload": row.payload}
            row.attempts += 1
            try:
                client.request("POST", OUTBOX_ENDPOINTS.get(row.type, "/api/events"), payload=body,
                               job_id=str(row.event_id))
            except client.ControlApiError as exc:
                row.last_error = str(exc)[:2000]
                row.save(update_fields=["attempts", "last_error", "updated_at"])
                log.warning("outbox event %s failed (attempt %s): %s", row.event_id, row.attempts, exc)
                continue
            row.sent_at, row.last_error = timezone.now(), ""
            row.save(update_fields=["attempts", "sent_at", "last_error", "updated_at"])
            sent += 1
    return sent


# --------------------------------------------------------------------------- usage
def bucket_size_bytes(bucket: str) -> int:
    if settings.STORAGE_BACKEND == "s3":
        from apps.core.storage import TenantStorage

        s3 = TenantStorage(bucket)._s3()
        total = 0
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
            total += sum(int(o.get("Size", 0)) for o in page.get("Contents", []))
        return total
    root = Path(settings.MEDIA_ROOT) / bucket
    if not root.exists():
        return 0
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def month_start(now=None):
    now = now or timezone.now()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def tenant_usage(tenant, start) -> dict:
    """Counts for one client, computed inside its schema. No personal data."""
    from django.db.models import Sum

    from apps.ai.models import LlmCall
    from apps.assessments.models import Assessment, Invitation
    from apps.hiring.models import OrgCandidate
    from apps.testing.models import CodingSubmission

    with schema_context(tenant.schema_name):
        tokens = LlmCall.objects.filter(created_at__gte=start).aggregate(i=Sum("tokens_in"), o=Sum("tokens_out"))
        usage = {
            "invitations_sent": Invitation.objects.filter(sent_at__gte=start).count(),
            "candidates_added": OrgCandidate.objects.filter(created_at__gte=start).count(),
            "assessments_created": Assessment.objects.filter(created_at__gte=start).count(),
            "ai_calls": LlmCall.objects.filter(created_at__gte=start).count(),
            "ai_tokens_in": int(tokens["i"] or 0),
            "ai_tokens_out": int(tokens["o"] or 0),
            "coding_submissions": CodingSubmission.objects.filter(submitted_at__gte=start).count(),
        }
    try:
        usage["storage_mb"] = round(bucket_size_bytes(tenant.storage_bucket) / (1024 * 1024), 2)
    except Exception:  # noqa: BLE001
        log.warning("storage size failed for %s", tenant.slug, exc_info=True)
        usage["storage_mb"] = None
    return usage


@shared_task(name="control_link.report_usage")
def report_usage() -> int:
    """Nightly: month-to-date usage per active client -> control_outbox (type usage)."""
    from apps.control_link.outbox import enqueue
    from apps.tenancy.models import Client, ClientStatus

    now = timezone.now()
    start = month_start(now)
    count = 0
    for tenant in Client.objects.filter(status=ClientStatus.ACTIVE).exclude(schema_name="public").order_by("slug"):
        if not schema_exists(tenant.schema_name):
            continue
        try:
            usage = tenant_usage(tenant, start)
        except Exception:  # noqa: BLE001
            log.exception("usage failed for %s", tenant.slug)
            continue
        enqueue(OutboxType.USAGE, {
            "slug": tenant.slug,
            "control_tenant_id": str(tenant.control_tenant_id) if tenant.control_tenant_id else None,
            "period": start.strftime("%Y-%m"),
            "period_start": start.isoformat(),
            "measured_at": now.isoformat(),
            "plan_code": tenant.plan_code,
            **usage,
        })
        count += 1
    return count
