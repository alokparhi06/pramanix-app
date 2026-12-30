"""Public schema: django-tenants Client and Domain, plus internal-API bookkeeping (v2 doc 7.1, 8)."""
from __future__ import annotations

import uuid

from django.contrib.postgres.functions import RandomUUID
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone
from django_tenants.models import DomainMixin, TenantMixin

from apps.core.models import BaseModel, choice_check


class ClientStatus(models.TextChoices):
    PROVISIONING = "provisioning", "Provisioning"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    CLOSED = "closed", "Closed"
    FAILED = "failed", "Failed"


class Client(TenantMixin):
    """One row per client schema in this install (plus the 'public' row). Mirrors the Control DB tenant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, db_default=RandomUUID(), editable=False)
    control_tenant_id = models.UUIDField(null=True, blank=True, unique=True)
    slug = models.SlugField(max_length=63, unique=True)
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=ClientStatus.choices, default=ClientStatus.PROVISIONING)
    plan_code = models.CharField(max_length=50, blank=True, default="")
    limits = models.JSONField(default=dict, blank=True)
    storage_bucket = models.CharField(max_length=63, blank=True, default="")
    schema_version = models.CharField(max_length=50, blank=True, default="")
    created_on = models.DateTimeField(default=timezone.now, db_default=Now())
    activated_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    drop_after = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    auto_create_schema = False  # provisioning service creates and migrates the schema explicitly
    auto_drop_schema = False

    class Meta:
        db_table = "tenancy_client"
        constraints = [choice_check("status", ClientStatus, "tenancy_client_status_chk")]

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"

    @property
    def is_servable(self) -> bool:
        return self.status == ClientStatus.ACTIVE


class Domain(DomainMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, db_default=RandomUUID(), editable=False)
    created_at = models.DateTimeField(default=timezone.now, db_default=Now())

    class Meta:
        db_table = "tenancy_domain"


class InternalJob(BaseModel):
    """Idempotency record for every internal API call from the Product Admin (by job id)."""

    job_id = models.CharField(max_length=100, unique=True)
    action = models.CharField(max_length=50)
    slug = models.CharField(max_length=63, blank=True, default="")
    status = models.CharField(max_length=20, default="running")  # running, done, failed
    request = models.JSONField(default=dict, blank=True)
    response = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "internal_jobs"
        constraints = [choice_check("status", ["running", "done", "failed"], "internal_jobs_status_chk")]


class SupportSession(BaseModel):
    """Time-boxed, read-only support access opened by the Product Admin (approved and audited there)."""

    client = models.ForeignKey(Client, on_delete=models.CASCADE, db_column="client_id", related_name="+")
    control_request_id = models.UUIDField(null=True, blank=True)
    admin_email = models.CharField(max_length=254)
    reason = models.TextField()
    token_hash = models.CharField(max_length=64, unique=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "support_sessions"

    @property
    def is_live(self) -> bool:
        now = timezone.now()
        return self.revoked_at is None and self.starts_at <= now < self.ends_at
