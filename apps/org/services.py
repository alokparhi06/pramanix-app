"""Organisation settings services: logo validation, report-mode switch-off, usage, retention (ORG-01..07, DAT-02, PRC-22)."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.storage import TenantStorage

log = logging.getLogger("pramanix.org")

LOGO_MAX_BYTES = 1024 * 1024
LOGO_PREFIX = "branding/logo."
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_SVG_BANNED_TAGS = {"script", "foreignobject", "iframe", "embed", "object", "handler", "listener", "use_external"}
_SVG_BAD_VALUE = re.compile(r"^\s*(javascript|vbscript|data\s*:\s*text/html)", re.I)
_SVG_BAD_STYLE = re.compile(r"javascript:|expression\s*\(|@import|url\s*\(\s*['\"]?\s*(?:javascript|https?:)", re.I)


# --------------------------------------------------------------------------------------------- logo (ORG-01)
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def check_svg(data: bytes) -> None:
    """Reject SVGs that could run script: <script>, event handlers, javascript: links, foreignObject, DTDs."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValidationError(_("The SVG file must be UTF-8 text."))
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise ValidationError(_("SVG files with a DOCTYPE or entities are not allowed."))
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ValidationError(_("The SVG file could not be read."))
    if _local(root.tag) != "svg":
        raise ValidationError(_("This is not an SVG image."))
    for el in root.iter():
        tag = _local(el.tag)
        if tag in _SVG_BANNED_TAGS:
            raise ValidationError(_("SVG logos may not contain scripts or embedded content."))
        if tag in {"set", "animate"} and _local(el.get("attributeName", "")).endswith("href"):
            raise ValidationError(_("SVG logos may not contain scripts or embedded content."))
        for name, value in el.attrib.items():
            attr = _local(name)
            if attr.startswith("on"):
                raise ValidationError(_("SVG logos may not contain event handlers."))
            if attr in {"href", "src", "action", "formaction", "values", "to", "from"} and _SVG_BAD_VALUE.search(value):
                raise ValidationError(_("SVG logos may not contain scripts or embedded content."))
            if attr in {"href"} and value.strip().lower().startswith(("http:", "https:", "//")):
                raise ValidationError(_("SVG logos may not load external resources."))
            if attr == "style" and _SVG_BAD_STYLE.search(value):
                raise ValidationError(_("SVG logos may not contain scripts or embedded content."))
        if tag == "style" and el.text and _SVG_BAD_STYLE.search(el.text):
            raise ValidationError(_("SVG logos may not contain scripts or embedded content."))


def validate_logo(upload) -> tuple[bytes, str]:
    """Return (bytes, extension) for a PNG or SVG up to 1 MB, else raise ValidationError (PRD 8.7)."""
    name = (getattr(upload, "name", "") or "").lower()
    size = getattr(upload, "size", None)
    if size is not None and size > LOGO_MAX_BYTES:
        raise ValidationError(_("The logo must be 1 MB or smaller."))
    data = upload.read(LOGO_MAX_BYTES + 1)
    if len(data) > LOGO_MAX_BYTES:
        raise ValidationError(_("The logo must be 1 MB or smaller."))
    if not data:
        raise ValidationError(_("The file is empty."))
    if data.startswith(PNG_MAGIC):
        if not name.endswith(".png"):
            raise ValidationError(_("Upload a PNG or SVG file."))
        return data, "png"
    if name.endswith(".svg"):
        check_svg(data)
        return data, "svg"
    raise ValidationError(_("Upload a PNG or SVG file."))


def save_logo(org, data: bytes, ext: str) -> str:
    storage = TenantStorage()
    for other in ("png", "svg"):
        if other != ext:
            storage.delete(LOGO_PREFIX + other)
    path = LOGO_PREFIX + ext
    storage.save(path, data, "image/svg+xml" if ext == "svg" else "image/png")
    org.logo_path = path
    org.save()
    return path


def remove_logo(org) -> None:
    if org.logo_path:
        TenantStorage().delete(org.logo_path)
    org.logo_path = ""
    org.save()


# --------------------------------------------------------------------------------------------- report mode (ORG-05)
def disable_report_sharing() -> dict:
    """Report mode switched off: disable every share link and report flag of this client; queue candidate emails.

    Runs inside the tenant request. Public rows are filtered by client so other tenants are untouched."""
    from apps.audit.models import Outbox
    from apps.candidates_global.models import Candidate, CandidateInvitationIndex
    from apps.sharing.models import ReportShare

    from .models import OrgSettings

    tenant = connection.tenant
    now = timezone.now()
    shares = ReportShare.objects.filter(client_id=tenant.pk, enabled=True)
    candidate_ids = set(shares.values_list("candidate_id", flat=True))
    n_shares = shares.update(enabled=False, revoked_at=now, revoked_reason="org_disabled", updated_at=now)
    n_index = CandidateInvitationIndex.objects.filter(client_id=tenant.pk).filter(
        Q(report_allowed=True) | ~Q(report_mode="off")).update(report_allowed=False, report_mode="off", updated_at=now)
    org = OrgSettings.get_solo()
    emails = 0
    for cand in Candidate.objects.filter(pk__in=candidate_ids, status="active"):
        Outbox.objects.create(event_type="email", payload={
            "to": cand.email,
            "subject": _("Your shared report links from %(org)s are disabled") % {"org": org.org_name},
            "template": "share_disabled",
            "context": {"name": cand.name, "org_name": org.org_name, "brand_color": org.brand_color,
                        "footer": org.report_footer},
            "language": cand.preferred_language or org.default_language,
        })
        emails += 1
    if emails:
        schema = connection.schema_name

        def _flush():
            from apps.audit.tasks import flush_tenant_outbox

            flush_tenant_outbox.delay(schema)

        transaction.on_commit(_flush)
    return {"shares_disabled": n_shares, "index_rows": n_index, "candidates_emailed": emails}


def sync_report_mode(mode: str) -> int:
    """Band <-> score_band switch: keep the candidate home index in step for reports that are allowed."""
    from apps.candidates_global.models import CandidateInvitationIndex

    return CandidateInvitationIndex.objects.filter(client_id=connection.tenant.pk, report_allowed=True).update(
        report_mode=mode, updated_at=timezone.now())


# --------------------------------------------------------------------------------------------- usage (ORG-07)
def month_start(now=None):
    now = timezone.localtime(now or timezone.now())
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage_this_month() -> dict:
    from apps.ai.models import LlmCall
    from apps.assessments.models import Invitation
    from apps.hiring.models import OrgCandidate
    from apps.testing.models import CodingSubmission

    start = month_start()
    ai = LlmCall.objects.filter(created_at__gte=start).aggregate(
        calls=Count("id"), tokens_in=Coalesce(Sum("tokens_in"), 0), tokens_out=Coalesce(Sum("tokens_out"), 0),
        errors=Count("id", filter=~Q(outcome="ok")), fallbacks=Count("id", filter=Q(via_fallback=True)))
    by_feature = list(LlmCall.objects.filter(created_at__gte=start).values("feature").annotate(
        calls=Count("id"), tokens=Coalesce(Sum("tokens_in"), 0) + Coalesce(Sum("tokens_out"), 0)).order_by("-calls")[:8])
    usage = {
        "month_start": start,
        "assessments_sent": Invitation.objects.filter(
            Q(sent_at__gte=start) | Q(sent_at__isnull=True, created_at__gte=start)).count(),
        "candidates_added": OrgCandidate.objects.filter(created_at__gte=start).count(),
        "ai_calls": ai["calls"],
        "ai_tokens": ai["tokens_in"] + ai["tokens_out"],
        "ai_tokens_in": ai["tokens_in"],
        "ai_tokens_out": ai["tokens_out"],
        "ai_errors": ai["errors"],
        "ai_fallbacks": ai["fallbacks"],
        "ai_by_feature": by_feature,
        "coding_submissions": CodingSubmission.objects.filter(submitted_at__gte=start).count(),
    }
    return usage


# keys a plan may carry in Client.limits -> usage key it caps
LIMIT_USAGE_KEYS = {
    "assessments_per_month": "assessments_sent", "max_assessments_per_month": "assessments_sent",
    "invitations_per_month": "assessments_sent",
    "candidates_per_month": "candidates_added", "max_candidates_per_month": "candidates_added",
    "ai_calls_per_month": "ai_calls", "ai_tokens_per_month": "ai_tokens",
    "coding_submissions_per_month": "coding_submissions",
}


def plan_limits(usage: dict) -> list[dict]:
    tenant = connection.tenant
    rows = []
    for key, value in sorted((getattr(tenant, "limits", None) or {}).items()):
        used_key = LIMIT_USAGE_KEYS.get(key)
        used = usage.get(used_key) if used_key else None
        pct = None
        if isinstance(value, int | float) and value and used is not None:
            pct = min(100, round(100 * used / value))
        rows.append({"key": key, "label": key.replace("_", " ").capitalize(), "limit": value, "used": used,
                     "percent": pct})
    return rows


# --------------------------------------------------------------------------------------------- retention (DAT-02, PRC-22)
def _due_candidates_qs(days: int):
    from apps.hiring.models import OrgCandidate

    cutoff = timezone.now() - timedelta(days=days)
    return (OrgCandidate.objects.filter(anonymised_at__isnull=True)
            .annotate(last_app=Max("applications__updated_at"), last_inv=Max("invitations__updated_at"))
            .annotate(last_activity=Greatest("updated_at", Coalesce("last_app", "updated_at"),
                                             Coalesce("last_inv", "updated_at")))
            .filter(last_activity__lt=cutoff))


def retention_due_count(days: int) -> int:
    return _due_candidates_qs(days).count()


def anonymise_candidate(oc, storage: TenantStorage | None = None) -> None:
    storage = storage or TenantStorage()
    if oc.resume_path:
        try:
            storage.delete(oc.resume_path)
        except Exception:  # noqa: BLE001 - file already gone is fine
            log.warning("resume delete failed for %s", oc.pk)
    type(oc).objects.filter(pk=oc.pk).update(
        name=_("Anonymised candidate"), email=f"anon+{oc.pk}@invalid", phone="", location="", current_title="",
        resume_path="", resume_filename="", resume_text="", resume_sha256="", parsed={}, notes="",
        anonymised_at=timezone.now(), updated_at=timezone.now())


def run_candidate_retention(days: int | None = None) -> int:
    from .models import OrgSettings

    days = days or OrgSettings.get_solo().retention_days
    storage = TenantStorage()
    n = 0
    for oc in _due_candidates_qs(days).iterator():
        anonymise_candidate(oc, storage)
        n += 1
    return n


def run_media_retention(days: int | None = None) -> dict:
    """Delete proctoring snapshots and reference photos of attempts older than the media retention period."""
    from apps.testing.models import Attempt, ProctoringEvent

    from .models import OrgSettings

    days = days or OrgSettings.get_solo().proctoring_retention_days
    cutoff = timezone.now() - timedelta(days=days)
    storage = TenantStorage()
    attempts = Attempt.objects.filter(media_deleted_at__isnull=True).filter(
        Q(submitted_at__lt=cutoff) | Q(submitted_at__isnull=True, started_at__lt=cutoff))
    stats = {"attempts": 0, "files": 0}
    for attempt in attempts.iterator():
        paths = list(ProctoringEvent.objects.filter(attempt=attempt).exclude(snapshot_path="")
                     .values_list("snapshot_path", flat=True))
        if attempt.reference_photo_path:
            paths.append(attempt.reference_photo_path)
        for path in set(paths):
            try:
                storage.delete(path)
                stats["files"] += 1
            except Exception:  # noqa: BLE001
                log.warning("media delete failed: %s", path)
        try:
            stats["files"] += storage.delete_prefix(f"proctoring/{attempt.pk}/")
        except Exception:  # noqa: BLE001
            pass
        ProctoringEvent.objects.filter(attempt=attempt).exclude(snapshot_path="").update(snapshot_path="")
        Attempt.objects.filter(pk=attempt.pk).update(reference_photo_path="", media_deleted_at=timezone.now(),
                                                     updated_at=timezone.now())
        stats["attempts"] += 1
    return stats


def media_removed_last_week() -> int:
    from apps.testing.models import Attempt

    return Attempt.objects.filter(media_deleted_at__gte=timezone.now() - timedelta(days=7)).count()


# --------------------------------------------------------------------------------------------- getting started
def onboarding_steps() -> list[dict]:
    from apps.assessments.models import Invitation
    from apps.hiring.models import JobDescription

    from .models import LlmConfig, OrgSettings

    org = OrgSettings.get_cached()
    llm = LlmConfig.objects.filter(pk=1).first()
    branded = bool(org.logo_path or org.display_name or org.brand_color.lower() != "#5b5bf6")
    ai_chosen = bool(llm and (llm.mode == "custom" or llm.last_tested_at
                              or (llm.updated_at - llm.created_at).total_seconds() > 1))
    return [
        {"key": "branding", "done": branded, "label": _("Set your branding"),
         "hint": _("Logo, brand colour and report footer."), "url": "/settings/", "icon": "palette"},
        {"key": "ai", "done": ai_chosen, "label": _("Choose an AI provider"),
         "hint": _("Use the platform default or connect your own."), "url": "/settings/ai/", "icon": "cpu"},
        {"key": "jd", "done": JobDescription.objects.exists(), "label": _("Create your first job description"),
         "hint": _("Skills are extracted automatically."), "url": "/jds/new/", "icon": "briefcase"},
        {"key": "sent", "done": Invitation.objects.exists(), "label": _("Send your first assessment"),
         "hint": _("Generate, review and send a test link."), "url": "/assessments/new/", "icon": "send"},
    ]
