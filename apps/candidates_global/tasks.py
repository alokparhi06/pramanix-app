"""Celery tasks for the candidate identity (public schema)."""
from __future__ import annotations

from celery import shared_task


@shared_task(name="candidates_global.process_deletions")
def process_deletions_task(candidate_ids: list[str] | None = None) -> int:
    """SHR-04: remove personal data across every client schema. Runs on request and daily (within 7 days)."""
    from .services import process_deletions

    return process_deletions(candidate_ids)
