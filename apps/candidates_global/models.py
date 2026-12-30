"""Public schema: candidate identity across all clients of this install (v2 doc 7.1)."""
from __future__ import annotations

from django.db import models
from django.utils import timezone

from apps.core.models import BaseModel, CIEmailField, choice_check


class CandidateStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    DELETION_REQUESTED = "deletion_requested", "Deletion requested"
    DELETED = "deleted", "Deleted"


class Candidate(BaseModel):
    email = CIEmailField(unique=True)
    name = models.CharField(max_length=200, blank=True, default="")
    phone = models.CharField(max_length=40, blank=True, default="")
    status = models.CharField(max_length=20, choices=CandidateStatus.choices, default=CandidateStatus.ACTIVE)
    preferred_language = models.CharField(max_length=15, blank=True, default="")
    last_login_at = models.DateTimeField(null=True, blank=True)
    deletion_requested_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "candidates"
        constraints = [choice_check("status", CandidateStatus, "candidates_status_chk")]

    def __str__(self) -> str:
        return self.email

    @property
    def is_active(self) -> bool:
        return self.status == CandidateStatus.ACTIVE


class CandidateOtp(BaseModel):
    """6-digit code, hashed; 10-minute validity; 5 wrong codes lock for 15 minutes (ACC-07)."""

    email = CIEmailField(db_index=True)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0, db_default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    request_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        db_table = "candidate_otps"
        indexes = [models.Index(fields=["email", "-created_at"], name="candidate_otps_email_idx")]


class CandidateSession(BaseModel):
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="sessions")
    refresh_token_hash = models.CharField(max_length=64, unique=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True, default="")
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "candidate_sessions"

    @property
    def is_live(self) -> bool:
        return self.revoked_at is None and self.expires_at > timezone.now()


class IndexStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"
    EXPIRED = "expired", "Expired"
    SUPERSEDED = "superseded", "Superseded"


class CandidateInvitationIndex(BaseModel):
    """Candidate home across clients of this install. Written by the client schema when an invitation changes.

    invitation_id points to <client schema>.invitations.id by value (no cross-schema FK)."""

    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="invitations")
    client = models.ForeignKey("tenancy.Client", on_delete=models.CASCADE, related_name="+")
    invitation_id = models.UUIDField()
    org_name = models.CharField(max_length=200)
    assessment_title = models.CharField(max_length=300)
    role_title = models.CharField(max_length=300, blank=True, default="")
    duration_min = models.PositiveIntegerField(default=0)
    question_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=IndexStatus.choices, default=IndexStatus.PENDING)
    expires_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    report_allowed = models.BooleanField(default=False)
    report_mode = models.CharField(max_length=20, blank=True, default="off")

    class Meta:
        db_table = "candidate_invitation_index"
        constraints = [
            models.UniqueConstraint(fields=["client", "invitation_id"], name="cii_client_invitation_uniq"),
            choice_check("status", IndexStatus, "cii_status_chk"),
        ]
