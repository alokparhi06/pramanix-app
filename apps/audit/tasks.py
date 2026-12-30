"""Tenant outbox processing: side effects queued inside a transaction (emails) are delivered afterwards."""
from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone
from django_tenants.utils import schema_context

log = logging.getLogger("pramanix.audit")

MAX_ATTEMPTS = 5
BATCH = 200


def _deliver(row) -> None:
    if row.event_type == "email":
        from apps.core.emails import email_delivery_off, send_email

        if email_delivery_off():  # org switched email off: drop it, do not retry
            log.info("outbox %s skipped: email delivery is off", row.pk)
            return
        p = row.payload or {}
        if not p.get("to") or not p.get("template"):
            raise ValueError("email payload needs 'to' and 'template'")
        ok = send_email(p["to"], p.get("subject", ""), p["template"], p.get("context") or {}, p.get("language"))
        if not ok:
            raise RuntimeError("email send failed")
        return
    raise LookupError(f"no handler for {row.event_type}")


def process_outbox(limit: int = BATCH) -> dict:
    """Process pending rows of the current schema. Failed rows retry with a growing delay, up to MAX_ATTEMPTS."""
    from .models import Outbox

    now = timezone.now()
    stats = {"sent": 0, "failed": 0, "skipped": 0}
    with transaction.atomic():
        rows = list(Outbox.objects.select_for_update(skip_locked=True)
                    .filter(processed_at__isnull=True, attempts__lt=MAX_ATTEMPTS, event_type="email")
                    .order_by("created_at")[:limit])
        for row in rows:
            if row.attempts and row.updated_at > now - timedelta(minutes=2 ** row.attempts):
                stats["skipped"] += 1
                continue
            try:
                _deliver(row)
            except Exception as exc:  # noqa: BLE001
                row.attempts += 1
                row.last_error = str(exc)[:2000]
                row.save(update_fields=["attempts", "last_error", "updated_at"])
                stats["failed"] += 1
                log.warning("outbox %s failed (%s): %s", row.pk, row.attempts, exc)
                continue
            row.processed_at = timezone.now()
            row.attempts += 1
            row.last_error = ""
            row.save(update_fields=["processed_at", "attempts", "last_error", "updated_at"])
            stats["sent"] += 1
    return stats


@shared_task(name="audit.flush_tenant_outbox")
def flush_tenant_outbox(schema_name: str) -> dict:
    with schema_context(schema_name):
        return process_outbox()


@shared_task(name="audit.flush_tenant_outbox_all")
def flush_tenant_outbox_all() -> dict:
    from apps.org.tasks import active_schemas

    out = {}
    for schema in active_schemas():
        try:
            out[schema] = flush_tenant_outbox(schema)
        except Exception:  # noqa: BLE001
            log.exception("outbox flush failed for %s", schema)
    return out
