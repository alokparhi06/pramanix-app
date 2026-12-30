"""Organisation background jobs: nightly retention (DAT-02, PRC-22) and AI UI translation."""
from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone
from django_tenants.utils import schema_context

log = logging.getLogger("pramanix.org")


def active_schemas() -> list[str]:
    from apps.tenancy.models import Client, ClientStatus

    return list(Client.objects.exclude(schema_name="public").filter(status=ClientStatus.ACTIVE)
                .values_list("schema_name", flat=True))


def _send_media_digest(removed: int) -> int:
    """Weekly note to Org Admins about proctoring media removed in the last 7 days."""
    from django.utils.translation import gettext as _
    from django.utils.translation import override

    from apps.accounts.models import User
    from apps.audit.models import Outbox

    from .models import OrgSettings

    org = OrgSettings.get_solo()
    sent = 0
    for admin in User.objects.filter(role="org_admin", status="active"):
        lang = admin.preferred_language or org.default_language
        with override(lang):
            subject = _("Weekly privacy digest: proctoring media removed")
        Outbox.objects.create(event_type="email", payload={
            "to": admin.email, "subject": subject, "template": "media_digest", "language": lang,
            "context": {"name": admin.name, "count": removed, "days": org.proctoring_retention_days,
                        "org_name": org.org_name, "brand_color": org.brand_color, "footer": org.report_footer},
        })
        sent += 1
    return sent


@shared_task(name="org.retention")
def retention_for_schema(schema_name: str, weekday: int | None = None) -> dict:
    """DAT-02 + PRC-22 for one client schema."""
    from . import services

    with schema_context(schema_name):
        anonymised = services.run_candidate_retention()
        media = services.run_media_retention()
        digest = 0
        weekday = timezone.localtime().weekday() if weekday is None else weekday
        if weekday == 0:  # Monday
            removed = services.media_removed_last_week()
            if removed:
                digest = _send_media_digest(removed)
        if anonymised or media["attempts"]:
            from apps.audit.services import audit

            audit(None, "org.retention_run", actor_type="system", entity_type="org_settings", entity_id="1",
                  detail={"anonymised": anonymised, "media_attempts": media["attempts"], "media_files": media["files"]})
        if digest:
            from apps.audit.tasks import flush_tenant_outbox

            flush_tenant_outbox(schema_name)
    result = {"schema": schema_name, "anonymised": anonymised, **{f"media_{k}": v for k, v in media.items()},
              "digest_emails": digest}
    log.info("retention %s", result)
    return result


@shared_task(name="org.retention_all")
def retention_all() -> list[dict]:
    out = []
    for schema in active_schemas():
        try:
            out.append(retention_for_schema(schema))
        except Exception:  # noqa: BLE001 - one tenant must not stop the others
            log.exception("retention failed for %s", schema)
    return out


@shared_task(name="org.translate_language")
def translate_language_task(schema_name: str, lang: str) -> dict:
    """Fill missing UI translations for one language with the org's AI provider (install-wide locale files)."""
    from apps.audit.services import audit

    from . import i18n_tools
    from .translate import translate_language

    with schema_context(schema_name):
        i18n_tools.merge_po(lang, i18n_tools.extract_catalog())
        stats = translate_language(lang)
        audit(None, "org.translations_generated", actor_type="system", entity_type="locale", entity_id=lang,
              detail=stats)
    return stats
