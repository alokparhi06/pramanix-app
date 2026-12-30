"""Celery tasks of the candidate runner. Tenant tasks take schema_name first and run inside schema_context."""
from __future__ import annotations

import logging

from celery import shared_task
from django_tenants.utils import schema_context

log = logging.getLogger(__name__)

GRADE_MAX_RETRIES = 3


@shared_task(name="testing.run_code")
def run_code(schema_name: str, run_id: str):
    """COD-08/10: execute a Run on the visible cases via Judge0; result cached and pushed to the browser."""
    from .services.runner import execute_run

    with schema_context(schema_name):
        job = execute_run(run_id)
    return (job or {}).get("status")


@shared_task(name="testing.grade_submission", bind=True, max_retries=GRADE_MAX_RETRIES)
def grade_submission(self, schema_name: str, submission_id: str, expected_count: int | None = None):
    """COD-09/12/15: grade a Submit on the hidden cases; retries with backoff, then marks it pending regrade."""
    from .models import CodingSubmission
    from .services.runner import grade_submission as grade
    from .services.runner import mark_grading_failed

    with schema_context(schema_name):
        sub = CodingSubmission.objects.select_related("question", "attempt").filter(pk=submission_id).first()
        if sub is None:
            return None
        try:
            sub = grade(sub, expected_count)
        except Exception as exc:  # noqa: BLE001 - Judge0 unavailable or similar
            log.warning("grading failed submission=%s try=%s: %s", submission_id, self.request.retries, exc)
            if self.request.retries < GRADE_MAX_RETRIES and not getattr(self.request, "is_eager", False):
                raise self.retry(exc=exc, countdown=5 * (2 ** self.request.retries))
            mark_grading_failed(sub)
            return "pending_regrade"
        return sub.status


@shared_task(name="testing.auto_submit_overdue")
def auto_submit_overdue(schema_name: str) -> int:
    from .services.runner import auto_submit_overdue as run

    with schema_context(schema_name):
        return run()


@shared_task(name="testing.auto_submit_overdue_all")
def auto_submit_overdue_all() -> int:
    """TST-03 backstop: every tenant schema, open attempts past deadline_at -> finalize_attempt(..., 'timeout')."""
    from django_tenants.utils import schema_exists

    from apps.tenancy.models import Client

    total = 0
    for schema in Client.objects.exclude(schema_name="public").exclude(status="closed") \
            .values_list("schema_name", flat=True):
        if not schema_exists(schema):
            continue
        try:
            total += auto_submit_overdue(schema)
        except Exception:  # noqa: BLE001
            log.exception("auto-submit sweep failed schema=%s", schema)
    return total


# aliases used by the runner service
run_code_task = run_code
grade_submission_task = grade_submission
