"""Invitations: send, re-issue, public index sync and token lookup (PRD INV-01..04, PRC-01; CONTRACTS §4).

Raw link tokens are never stored: the invitation keeps a SHA-256 hash for lookup and an AES-GCM copy
(token_enc) so HR can copy the link again later (INV-01).
"""
from __future__ import annotations

import logging
from datetime import UTC, timedelta

from django.db import connection, transaction
from django.utils import formats, timezone, translation
from django.utils.translation import gettext as _

from apps.core.emails import send_email
from apps.core.security import decrypt, encrypt, hash_token, new_token
from apps.core.urls_util import candidate_url

from .models import (
    AssessmentProctoring,
    AssessmentStatus,
    Invitation,
    InvitationStatus,
)
from .services import MAX_VALIDITY_H, MIN_VALIDITY_H, AssessmentError, proctoring_initial

log = logging.getLogger(__name__)


def _client():
    from apps.tenancy.models import Client

    tenant = getattr(connection, "tenant", None)
    if tenant is not None and getattr(tenant, "pk", None) and getattr(tenant, "slug", None):
        return tenant
    return Client.objects.get(schema_name=connection.schema_name)


def _org():
    from apps.org.models import OrgSettings

    return OrgSettings.get_solo()


def _org_name(org=None) -> str:
    org = org or _org()
    return org.display_name or _client().name


def candidate_link(invitation: Invitation, raw_token: str) -> str:
    return candidate_url(f"/t/{_client().slug}/{raw_token}/")


def stored_link(invitation: Invitation) -> str:
    """Copy-link for HR, rebuilt from the encrypted token (empty if it cannot be decrypted)."""
    try:
        raw = decrypt(invitation.token_enc)
    except Exception:  # noqa: BLE001
        return ""
    return candidate_link(invitation, raw) if raw else ""


def find_by_token(raw_token: str) -> Invitation | None:
    if not raw_token:
        return None
    return (Invitation.objects.select_related("assessment", "org_candidate")
            .filter(token_hash=hash_token(raw_token)).first())


def sync_index(invitation: Invitation) -> None:
    """Upsert the public CandidateInvitationIndex row for this invitation (candidate home across clients)."""
    from apps.candidates_global.models import CandidateInvitationIndex
    from apps.org.models import ReportMode

    org = _org()
    a = invitation.assessment
    attempt = _attempt(invitation)
    CandidateInvitationIndex.objects.update_or_create(
        client_id=_client().pk, invitation_id=invitation.pk,
        defaults={
            "candidate_id": invitation.candidate_id,
            "org_name": _org_name(org)[:200],
            "assessment_title": a.title[:300],
            "role_title": (a.jd.title if a.jd_id else "")[:300],
            "duration_min": a.duration_min,
            "question_count": a.items.count() or a.question_count,
            "status": invitation.status,
            "expires_at": invitation.expires_at,
            "started_at": getattr(attempt, "started_at", None),
            "submitted_at": getattr(attempt, "submitted_at", None),
            "report_allowed": org.report_mode != ReportMode.OFF,
            "report_mode": org.report_mode,
        },
    )


def _attempt(invitation):
    try:
        return invitation.attempt
    except Exception:  # noqa: BLE001 - RelatedObjectDoesNotExist or testing app not ready
        return None


def _public_candidate(org_candidate):
    from apps.candidates_global.models import Candidate

    cand, created = Candidate.objects.get_or_create(
        email=org_candidate.email.strip().lower(),
        defaults={"name": org_candidate.name[:200], "phone": org_candidate.phone[:40]})
    if not created and not cand.name and org_candidate.name:
        cand.name = org_candidate.name[:200]
        cand.save(update_fields=["name", "updated_at"])
    if org_candidate.candidate_id != cand.pk:
        org_candidate.candidate_id = cand.pk
        org_candidate.save(update_fields=["candidate_id", "updated_at"])
    return cand


def _freeze_proctoring(assessment) -> AssessmentProctoring:
    prof, _created = AssessmentProctoring.objects.get_or_create(assessment=assessment,
                                                                defaults=proctoring_initial())
    if prof.frozen_at is None:
        prof.frozen_at = timezone.now()
        prof.save(update_fields=["frozen_at", "updated_at"])
    return prof


def _issue(assessment, org_candidate, *, sent_by, validity_hours: int, message: str, application,
           reissue_of: Invitation | None = None, reason: str = "") -> tuple[Invitation, str]:
    cand = _public_candidate(org_candidate)
    raw = new_token()
    now = timezone.now()
    inv = Invitation.objects.create(
        assessment=assessment, org_candidate=org_candidate, application=application, candidate_id=cand.pk,
        token_hash=hash_token(raw), token_enc=encrypt(raw), status=InvitationStatus.PENDING,
        expires_at=now + timedelta(hours=validity_hours), message=message, sent_by=sent_by, sent_at=now,
        reissue_of=reissue_of, reissue_reason=reason[:500])
    _freeze_proctoring(assessment)
    if application is not None:
        from apps.hiring.models import ApplicationStatus

        if application.status != ApplicationStatus.IN_PROGRESS:
            application.status = ApplicationStatus.ASSESSMENT_SENT
            application.status_changed_at = now
            application.save(update_fields=["status", "status_changed_at", "updated_at"])
    sync_index(inv)
    return inv, candidate_link(inv, raw)


def _validate_validity(validity_hours) -> int:
    try:
        hours = int(validity_hours)
    except (TypeError, ValueError):
        raise AssessmentError(_("Link validity must be 24 hours to 14 days.")) from None
    if not (MIN_VALIDITY_H <= hours <= MAX_VALIDITY_H):
        raise AssessmentError(_("Link validity must be 24 hours to 14 days."))
    return hours


def send_invitation(assessment, org_candidate, *, sent_by, validity_hours: int, message: str = "",
                    application=None, send_email: bool = True) -> tuple[Invitation, str]:
    """INV-01: send an approved assessment. Returns (invitation, candidate link)."""
    if assessment.status != AssessmentStatus.APPROVED:
        raise AssessmentError(_("Only an approved assessment can be sent."))
    hours = _validate_validity(validity_hours)
    message = (message or "").strip()
    if len(message) > 1000:
        raise AssessmentError(_("The message is limited to 1,000 characters."))
    if org_candidate.anonymised_at:
        raise AssessmentError(_("This candidate's data was anonymised."))
    with transaction.atomic():
        inv, link = _issue(assessment, org_candidate, sent_by=sent_by, validity_hours=hours, message=message,
                           application=application)
    if send_email:
        _email(inv, link, "assessment_invite",
               _subject("invite", assessment.language))
    return inv, link


def reissue(invitation: Invitation, *, reason: str, by) -> tuple[Invitation, str]:
    """INV-03: new link, old one superseded; an open attempt is auto-submitted with reason 'superseded'."""
    reason = (reason or "").strip()
    if not reason:
        raise AssessmentError(_("A reason is required to re-issue a link."))
    if len(reason) > 500:
        raise AssessmentError(_("The reason is limited to 500 characters."))
    if invitation.status == InvitationStatus.SUPERSEDED:
        raise AssessmentError(_("This link was already re-issued."))
    from apps.org.models import OrgSettings

    hours = OrgSettings.get_solo().default_link_validity_hours
    with transaction.atomic():
        old = Invitation.objects.select_for_update().get(pk=invitation.pk)
        attempt = _attempt(old)
        if attempt is not None and attempt.status == "in_progress":
            try:
                from apps.testing.services.scoring import finalize_attempt
            except ImportError:
                log.warning("scoring service unavailable; attempt %s left open on re-issue", attempt.pk)
            else:
                finalize_attempt(attempt, "superseded")
                old.refresh_from_db()
        new, link = _issue(old.assessment, old.org_candidate, sent_by=by, validity_hours=hours,
                           message=old.message, application=old.application, reissue_of=old, reason=reason)
        old.status = InvitationStatus.SUPERSEDED
        old.superseded_by = new
        old.save(update_fields=["status", "superseded_by", "updated_at"])
        sync_index(old)
    _email(new, link, "assessment_reissued", _subject("reissued", new.assessment.language))
    return new, link


def _subject(kind: str, language: str) -> str:
    with translation.override(language):
        org = {"org": _org_name()}
        if kind == "reissued":
            return _("A new assessment link from %(org)s") % org
        if kind == "reminder":
            return _("Reminder: your assessment from %(org)s closes soon") % org
        return _("Your assessment from %(org)s") % org


def _email_context(inv: Invitation, link: str) -> dict:
    from zoneinfo import ZoneInfo

    org = _org()
    a = inv.assessment
    try:
        tz = ZoneInfo(org.timezone)
    except Exception:  # noqa: BLE001
        tz = UTC
    with translation.override(a.language):
        deadline = formats.date_format(inv.expires_at.astimezone(tz), "DATETIME_FORMAT")
    return {
        "org_name": _org_name(org), "brand_color": org.brand_color, "footer": org.report_footer or None,
        "candidate_name": inv.org_candidate.name, "assessment_title": a.title,
        "role_title": a.jd.title if a.jd_id else "", "duration": a.duration_min,
        "question_count": a.items.count() or a.question_count, "deadline": deadline,
        "timezone": org.timezone, "link": link, "message": inv.message, "hr_contact": org.hr_contact_email,
    }


def _email(inv: Invitation, link: str, template: str, subject: str) -> bool:
    ok = send_email(inv.org_candidate.email, subject, template, _email_context(inv, link),
                    language=inv.assessment.language)
    if ok and template != "assessment_reminder":
        Invitation.objects.filter(pk=inv.pk).update(email_sent=True)
        inv.email_sent = True
    return ok


def send_reminder(inv: Invitation) -> bool:
    """INV-04 reminder email, 24 hours before expiry when not started."""
    link = stored_link(inv)
    if not link:
        return False
    ok = _email(inv, link, "assessment_reminder",
                _subject("reminder", inv.assessment.language))
    if ok:
        inv.reminder_sent_at = timezone.now()
        Invitation.objects.filter(pk=inv.pk).update(reminder_sent_at=inv.reminder_sent_at)
    return ok
