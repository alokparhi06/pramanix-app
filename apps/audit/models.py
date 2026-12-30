"""Client schema: audit log of staff actions and a tenant outbox for notifications (PRD DAT-01)."""
from __future__ import annotations

from django.db import models

from apps.core.models import BaseModel, choice_check


class ActorType(models.TextChoices):
    USER = "user", "Staff user"
    CANDIDATE = "candidate", "Candidate"
    SYSTEM = "system", "System"
    SUPPORT = "support", "Pramanix support"
    CONTROL = "control", "Product Admin"


class AuditLog(models.Model):
    id = models.BigAutoField(primary_key=True)
    actor_type = models.CharField(max_length=20, choices=ActorType.choices)
    actor_id = models.UUIDField(null=True, blank=True)
    actor_email = models.CharField(max_length=254, blank=True, default="")
    action = models.CharField(max_length=80)
    entity_type = models.CharField(max_length=60, blank=True, default="")
    entity_id = models.CharField(max_length=64, blank=True, default="")
    detail = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "audit_log"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["entity_type", "entity_id"], name="audit_log_entity_idx")]
        constraints = [choice_check("actor_type", ActorType, "audit_log_actor_type_chk")]


class Outbox(BaseModel):
    """Notifications and side effects produced inside a transaction and processed afterwards."""

    event_type = models.CharField(max_length=60)
    payload = models.JSONField(default=dict)
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        db_table = "outbox"
        indexes = [models.Index(fields=["processed_at", "created_at"], name="outbox_pending_idx")]
