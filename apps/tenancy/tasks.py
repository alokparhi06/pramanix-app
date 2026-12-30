"""Tenant lifecycle background jobs."""
from __future__ import annotations

import logging

from celery import shared_task

log = logging.getLogger("pramanix.tenancy")


@shared_task(name="tenancy.export_tenant")
def export_tenant_task(schema_name: str, slug: str) -> str:
    """Export a closed tenant's schema before the drop grace period ends (v2 doc 8, close)."""
    from .export import ExportError, export_schema

    try:
        path = export_schema(schema_name, slug)
    except ExportError as exc:
        log.error("export of %s failed: %s", slug, exc)
        return ""
    log.info("exported %s to %s", slug, path)
    return str(path)


@shared_task(name="tenancy.drop_closed_schemas")
def drop_closed_schemas_task() -> list[str]:
    """Nightly: drop schemas of closed tenants whose grace period has ended."""
    from .services import drop_closed_schemas

    dropped = drop_closed_schemas()
    if dropped:
        log.warning("dropped closed tenant schemas: %s", ", ".join(dropped))
    return dropped
