"""Client schema: AI call log and background AI jobs (PRD LLM-04, AIG-03, COD-04/05)."""
from __future__ import annotations

from django.db import models

from apps.core.models import BaseModel, choice_check


class LlmCall(BaseModel):
    feature = models.CharField(max_length=60)
    provider = models.CharField(max_length=30)
    model = models.CharField(max_length=100)
    via_fallback = models.BooleanField(default=False)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=20, default="ok")  # ok, error, invalid
    error = models.TextField(blank=True, default="")
    related_type = models.CharField(max_length=40, blank=True, default="")
    related_id = models.UUIDField(null=True, blank=True)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        db_table = "llm_calls"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["created_at"], name="llm_calls_created_idx")]
        constraints = [choice_check("outcome", ["ok", "error", "invalid"], "llm_calls_outcome_chk")]


class JobKind(models.TextChoices):
    JD_EXTRACT = "jd_extract", "JD skill extraction"
    RESUME_PARSE = "resume_parse", "Resume parsing"
    GENERATE_PAPER = "generate_paper", "Paper generation"
    REGENERATE_QUESTION = "regenerate_question", "Question regeneration"
    CODING_GENERATE = "coding_generate", "Coding problem generation"
    CODING_VERIFY = "coding_verify", "Coding reference verification"
    BULK_UPLOAD = "bulk_upload", "Bulk resume upload"


class JobStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    RUNNING = "running", "Running"
    DONE = "done", "Done"
    FAILED = "failed", "Failed"


class AiJob(BaseModel):
    kind = models.CharField(max_length=30, choices=JobKind.choices)
    status = models.CharField(max_length=10, choices=JobStatus.choices, default=JobStatus.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0)
    target_type = models.CharField(max_length=40, blank=True, default="")
    target_id = models.UUIDField(null=True, blank=True)
    params = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ai_jobs"
        ordering = ["-created_at"]
        constraints = [
            choice_check("kind", JobKind, "ai_jobs_kind_chk"),
            choice_check("status", JobStatus, "ai_jobs_status_chk"),
        ]
