"""Celery entry point for AI jobs. Runs inside the tenant schema named by the first argument."""
from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone
from django.utils.translation import gettext as _
from django_tenants.utils import schema_context

from .models import AiJob, JobKind, JobStatus

log = logging.getLogger(__name__)


def _after_resume_parsed(oc) -> None:
    try:
        from apps.hiring.services import after_resume_parsed
    except ImportError:
        after_resume_parsed = None
    if after_resume_parsed is not None:
        after_resume_parsed(oc)
        return
    from .services import compute_match

    for app in oc.applications.select_related("jd", "org_candidate"):
        compute_match(app)


def _run(job: AiJob) -> dict:
    from . import services
    from .jobs import resolve_target

    target = resolve_target(job)
    params = job.params or {}
    if job.kind == JobKind.BULK_UPLOAD:
        from apps.hiring.services import process_bulk_upload

        return process_bulk_upload(job) or {}
    if target is None:
        raise LookupError(_("The item this job works on no longer exists."))
    if job.kind == JobKind.JD_EXTRACT:
        services.extract_jd(target)
        n = 0
        for app in target.applications.select_related("jd", "org_candidate"):
            services.compute_match(app)
            n += 1
        return {"skills": target.skills.count(), "matches": n}
    if job.kind == JobKind.RESUME_PARSE:
        services.parse_resume(target)
        _after_resume_parsed(target)
        return {"skills": target.skills.count()}
    if job.kind == JobKind.GENERATE_PAPER:
        services.generate_paper(target, job, bank_only=bool(params.get("bank_only")))
        return {"items": target.items.count()}
    if job.kind == JobKind.REGENERATE_QUESTION:
        item = services.regenerate_item(target)
        return {"item_id": str(item.pk), "question_id": str(item.question_id)}
    if job.kind == JobKind.CODING_GENERATE:
        from apps.assessments.models import AssessmentQuestion, Section

        q = services.generate_coding_question(target, params.get("skill") or "Programming",
                                              params.get("difficulty") or "medium")
        out = {"question_id": str(q.pk), "verification_status": q.coding.verification_status}
        if params.get("add_to_paper", True):
            last = target.items.order_by("-sequence").first()
            item = AssessmentQuestion.objects.create(
                assessment=target, question=q, section=Section.CODING, sequence=(last.sequence + 1) if last else 1,
                points=params.get("points") or services.CODING_POINTS, source="ai")
            out["item_id"] = str(item.pk)
        return out
    if job.kind == JobKind.CODING_VERIFY:
        return {"passed": services.verify_coding(target)}
    raise ValueError(f"Unknown job kind {job.kind}")


def execute_job(job_id: str) -> AiJob | None:
    job = AiJob.objects.filter(pk=job_id).first()
    if job is None or job.status in (JobStatus.DONE, JobStatus.RUNNING):
        return job
    job.status = JobStatus.RUNNING
    job.started_at = timezone.now()
    job.attempts = (job.attempts or 0) + 1
    job.save(update_fields=["status", "started_at", "attempts", "updated_at"])
    try:
        result = _run(job)
    except Exception as exc:  # job failures are shown to staff with a retry button
        from .judge0 import Judge0Error
        from .provider import AiError
        from .textextract import ExtractError

        if isinstance(exc, (AiError, Judge0Error, ExtractError, LookupError, ValueError)):
            message = str(exc)
        else:
            log.exception("AI job %s (%s) failed", job.pk, job.kind)
            message = _("Something went wrong while processing. Please retry.")
        job.refresh_from_db(fields=["progress"])
        job.status = JobStatus.FAILED
        job.error = message[:2000]
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "error", "finished_at", "updated_at"])
        return job
    data = dict(job.result or {})
    data.update(result if isinstance(result, dict) else {})
    if (job.params or {}).get("redirect"):
        data["redirect"] = job.params["redirect"]
    job.status = JobStatus.DONE
    job.progress = 100
    job.result = data
    job.error = ""
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "progress", "result", "error", "finished_at", "updated_at"])
    return job


@shared_task(name="ai.run_job")
def run_job(schema_name: str, job_id: str) -> None:
    with schema_context(schema_name):
        execute_job(job_id)
