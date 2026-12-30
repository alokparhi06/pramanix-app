"""Public schema: outbox of events to the Product Admin application (v2 doc 7.1, 8)."""
from __future__ import annotations

import uuid

from django.db import models

from apps.core.models import BaseModel, choice_check


class OutboxType(models.TextChoices):
    USAGE = "usage", "Usage"
    HEARTBEAT = "heartbeat", "Heartbeat"
    ALIAS_PENDING = "alias_pending", "Pending skill alias"
    TENANT_STATUS = "tenant_status", "Tenant status"


class ControlOutbox(BaseModel):
    event_id = models.UUIDField(unique=True, default=uuid.uuid4)
    type = models.CharField(max_length=20, choices=OutboxType.choices)
    payload = models.JSONField(default=dict)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0, db_default=0)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        db_table = "control_outbox"
        indexes = [models.Index(fields=["sent_at", "created_at"], name="control_outbox_pending_idx")]
        constraints = [choice_check("type", OutboxType, "control_outbox_type_chk")]
