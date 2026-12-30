"""Public schema: public report snapshots. The verify page never touches a client schema (v2 doc 7.1)."""
from __future__ import annotations

from django.db import models

from apps.core.models import BaseModel


class ReportShare(BaseModel):
    public_id = models.CharField(max_length=24, unique=True)
    candidate = models.ForeignKey("candidates_global.Candidate", on_delete=models.CASCADE, related_name="shares")
    client = models.ForeignKey("tenancy.Client", on_delete=models.CASCADE, related_name="+")
    invitation_id = models.UUIDField()
    verification_id = models.CharField(max_length=24, db_index=True)
    snapshot = models.JSONField(default=dict)
    og_image_key = models.CharField(max_length=300, blank=True, default="")
    enabled = models.BooleanField(default=True)
    view_count = models.PositiveIntegerField(default=0, db_default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=40, blank=True, default="")  # candidate, org_disabled, deleted

    class Meta:
        db_table = "report_shares"
        constraints = [
            models.UniqueConstraint(fields=["client", "invitation_id"], name="report_shares_client_inv_uniq")
        ]
