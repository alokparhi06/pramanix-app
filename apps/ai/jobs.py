"""Background AI jobs: create an AiJob and dispatch the Celery task after the transaction commits.

Callers may pass params["redirect"] (a URL); when the job finishes it is copied to job.result["redirect"] and the
job status partial (ai:job_status) answers with HX-Redirect to it.
"""
from __future__ import annotations

from django.apps import apps as django_apps
from django.db import connection, transaction
from django.utils import timezone

from .models import AiJob, JobKind, JobStatus


def _target_label(target) -> str:
    return target._meta.label_lower if target is not None else ""


def resolve_target(job: AiJob):
    if not job.target_type or not job.target_id:
        return None
    model = django_apps.get_model(job.target_type)
    return model.objects.filter(pk=job.target_id).first()


def _mark_target_pending(kind: str, target) -> None:
    """Reflect 'working' on the target immediately so screens show it before the worker starts."""
    if target is None:
        return
    label = _target_label(target)
    if kind == JobKind.JD_EXTRACT and label == "hiring.jobdescription":
        type(target).objects.filter(pk=target.pk).update(extraction_status="pending", updated_at=timezone.now())
    elif kind == JobKind.RESUME_PARSE and label == "hiring.orgcandidate":
        type(target).objects.filter(pk=target.pk).update(parse_status="pending", updated_at=timezone.now())
    elif kind == JobKind.GENERATE_PAPER and label == "assessments.assessment":
        type(target).objects.filter(pk=target.pk).update(status="generating", generation_progress=0,
                                                         generation_error="", updated_at=timezone.now())


def dispatch(job: AiJob) -> None:
    from .tasks import run_job

    schema = connection.schema_name
    job_id = str(job.pk)
    transaction.on_commit(lambda: run_job.delay(schema, job_id))


def start_job(kind: str, target, params: dict | None = None, user=None) -> AiJob:
    """Create an AiJob for `target` (a model instance or None) and queue it on commit."""
    if kind not in JobKind.values:
        raise ValueError(f"Unknown AI job kind: {kind}")
    job = AiJob.objects.create(
        kind=kind, status=JobStatus.QUEUED, target_type=_target_label(target),
        target_id=getattr(target, "pk", None) if target is not None else None, params=dict(params or {}),
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    _mark_target_pending(kind, target)
    dispatch(job)
    return job


def retry_job(job: AiJob) -> AiJob:
    """Queue a failed job again (AIG-10 retry)."""
    if job.status != JobStatus.FAILED:
        return job
    job.status = JobStatus.QUEUED
    job.error = ""
    job.progress = 0
    job.finished_at = None
    job.save(update_fields=["status", "error", "progress", "finished_at", "updated_at"])
    _mark_target_pending(job.kind, resolve_target(job))
    dispatch(job)
    return job
