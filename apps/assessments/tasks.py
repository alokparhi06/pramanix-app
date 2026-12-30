"""Periodic invitation jobs (beat schedule in pramanix/celery.py): expiry and INV-04 reminders.

The *_all tasks iterate every active client schema; per-schema work runs inside schema_context.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone
from django_tenants.utils import schema_context

log = logging.getLogger(__name__)


def _active_schemas() -> list[str]:
    from apps.tenancy.models import Client, ClientStatus

    return list(Client.objects.filter(status=ClientStatus.ACTIVE).exclude(schema_name="public")
                .values_list("schema_name", flat=True))


@shared_task(name="assessments.expire_invitations")
def expire_invitations(schema_name: str) -> int:
    """Pending invitations past expires_at → expired, and the candidate index is updated."""
    from .invitations import sync_index
    from .models import Invitation, InvitationStatus

    n = 0
    with schema_context(schema_name):
        now = timezone.now()
        for inv in (Invitation.objects.select_related("assessment", "assessment__jd")
                    .filter(status=InvitationStatus.PENDING, expires_at__lte=now)):
            inv.status = InvitationStatus.EXPIRED
            inv.save(update_fields=["status", "updated_at"])
            sync_index(inv)
            n += 1
    return n


@shared_task(name="assessments.expire_invitations_all")
def expire_invitations_all() -> dict:
    out = {}
    for schema in _active_schemas():
        try:
            out[schema] = expire_invitations(schema)
        except Exception:  # noqa: BLE001 - one tenant must not stop the others
            log.exception("expire_invitations failed schema=%s", schema)
    return out


@shared_task(name="assessments.send_reminders")
def send_reminders(schema_name: str) -> int:
    """INV-04: pending, not started, expiring within 24 hours, reminder not yet sent."""
    from .invitations import send_reminder
    from .models import Invitation, InvitationStatus

    n = 0
    with schema_context(schema_name):
        now = timezone.now()
        qs = (Invitation.objects.select_related("assessment", "assessment__jd", "org_candidate")
              .filter(status=InvitationStatus.PENDING, reminder_sent_at__isnull=True,
                      expires_at__gt=now, expires_at__lte=now + timedelta(hours=24))
              .filter(attempt__isnull=True))
        for inv in qs:
            if send_reminder(inv):
                n += 1
    return n


@shared_task(name="assessments.send_reminders_all")
def send_reminders_all() -> dict:
    out = {}
    for schema in _active_schemas():
        try:
            out[schema] = send_reminders(schema)
        except Exception:  # noqa: BLE001
            log.exception("send_reminders failed schema=%s", schema)
    return out
