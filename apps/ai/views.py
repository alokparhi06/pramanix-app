"""Job status partial (HTMX) and retry for background AI jobs. Staff only."""
from __future__ import annotations

from django.http import HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from apps.accounts.permissions import staff_required
from apps.audit.services import audit

from .jobs import retry_job
from .models import AiJob, JobStatus


def _respond(request, job: AiJob, *, was_running: bool) -> HttpResponse:
    finished = job.status == JobStatus.DONE
    target = (job.result or {}).get("redirect")
    if finished and was_running:
        if not request.htmx:
            return redirect(target or request.META.get("HTTP_REFERER") or "/")
        resp = HttpResponse(status=200)
        if target:
            resp["HX-Redirect"] = target
        else:
            resp["HX-Refresh"] = "true"
        return resp
    return render(request, "ai/job_status.html", {
        "job": job, "polling": job.status in (JobStatus.QUEUED, JobStatus.RUNNING)})


@staff_required
@require_GET
def job_status(request, pk):
    job = get_object_or_404(AiJob, pk=pk)
    # "from=running" is sent only by the partial's own poll, so a page that embeds a finished job
    # does not refresh itself in a loop.
    return _respond(request, job, was_running=request.GET.get("from") == "running")


@staff_required
def job_retry(request, pk):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    job = get_object_or_404(AiJob, pk=pk)
    if job.status == JobStatus.FAILED:
        retry_job(job)
        audit(request, "ai.job_retry", job, {"kind": job.kind})
        job.refresh_from_db()
    return _respond(request, job, was_running=job.status == JobStatus.DONE)
