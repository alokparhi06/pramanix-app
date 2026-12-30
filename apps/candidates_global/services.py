"""Candidate identity: email OTP sign-in (ACC-07), sessions, and account deletion (SHR-04).

Everything here lives in the public schema. The only place that reaches into client schemas is
`process_deletions`, which anonymises OrgCandidate rows by candidate_id inside each client's schema_context.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core import ratelimit
from apps.core.emails import send_email
from apps.core.security import hmac_sign, new_otp, new_token

from .models import Candidate, CandidateInvitationIndex, CandidateOtp, CandidateSession, CandidateStatus

log = logging.getLogger(__name__)

OTP_SEND_PER_EMAIL_HOUR = 5
OTP_SEND_PER_IP_10MIN = 20
OTP_VERIFY_PER_IP_10MIN = 40


def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def _otp_hash(email: str, code: str) -> str:
    return hmac_sign(settings.SECRET_KEY, f"cand-otp:{normalise_email(email)}:{code}".encode())


def current_client():
    """The tenant Client when serving a dedicated host (acme.pramanix.ai/candidate), else None."""
    tenant = getattr(connection, "tenant", None)
    if tenant is None or tenant.schema_name == "public":
        return None
    return tenant


def invitations_for(candidate: Candidate):
    qs = CandidateInvitationIndex.objects.filter(candidate=candidate).select_related("client")
    client = current_client()
    if client is not None:
        qs = qs.filter(client_id=client.pk)
    return qs.exclude(client__status="closed")


def is_invited(email: str) -> bool:
    """ACC-07: a code is sent only when this email has an invitation (on this host)."""
    cand = Candidate.objects.filter(email__iexact=normalise_email(email), status=CandidateStatus.ACTIVE).first()
    return bool(cand) and invitations_for(cand).exists()


def lock_until(email: str):
    row = (CandidateOtp.objects.filter(email__iexact=normalise_email(email), locked_until__gt=timezone.now())
           .order_by("-locked_until").first())
    return row.locked_until if row else None


# --------------------------------------------------------------------------- request a code
def request_otp(email: str, ip: str | None = None, language: str | None = None) -> bool:
    """Send a code if (and only if) the email is invited. Returns whether a mail was sent.

    The caller must show the same response regardless of the return value."""
    email = normalise_email(email)
    if not email or "@" not in email:
        return False
    if ratelimit.hit(f"cotp-send-email:{email}", OTP_SEND_PER_EMAIL_HOUR, 3600):
        return False
    if lock_until(email):
        return False
    if not is_invited(email):
        return False
    now = timezone.now()
    code = new_otp()
    with transaction.atomic():
        CandidateOtp.objects.filter(email__iexact=email, consumed_at__isnull=True).update(consumed_at=now)
        CandidateOtp.objects.create(
            email=email, code_hash=_otp_hash(email, code),
            expires_at=now + timedelta(minutes=settings.CANDIDATE_OTP_MINUTES), request_ip=ip or None)
    cand = Candidate.objects.filter(email__iexact=email).first()
    send_email(email, _("Your Pramanix sign-in code"), "candidate_otp",
               {"code": code, "minutes": settings.CANDIDATE_OTP_MINUTES},
               language=language or (cand.preferred_language if cand else None))
    return True


# --------------------------------------------------------------------------- verify a code
@dataclass
class OtpResult:
    ok: bool
    candidate: Candidate | None = None
    error: str = ""  # invalid, expired, locked
    remaining: int = 0


def verify_otp(email: str, code: str) -> OtpResult:
    email = normalise_email(email)
    code = (code or "").strip()
    now = timezone.now()
    with transaction.atomic():
        if lock_until(email):
            return OtpResult(False, error="locked")
        otp = (CandidateOtp.objects.select_for_update()
               .filter(email__iexact=email, consumed_at__isnull=True).order_by("-created_at").first())
        if otp is None:
            return OtpResult(False, error="invalid")
        if otp.expires_at <= now:
            return OtpResult(False, error="expired")
        if not (len(code) == 6 and code.isdigit() and otp.code_hash == _otp_hash(email, code)):
            otp.attempts += 1
            if otp.attempts >= settings.CANDIDATE_OTP_MAX_ATTEMPTS:
                otp.locked_until = now + timedelta(minutes=settings.CANDIDATE_OTP_LOCK_MINUTES)
                otp.consumed_at = now
                otp.save(update_fields=["attempts", "locked_until", "consumed_at", "updated_at"])
                return OtpResult(False, error="locked")
            otp.save(update_fields=["attempts", "updated_at"])
            return OtpResult(False, error="invalid",
                             remaining=settings.CANDIDATE_OTP_MAX_ATTEMPTS - otp.attempts)
        otp.consumed_at = now
        otp.save(update_fields=["consumed_at", "updated_at"])
        cand = Candidate.objects.filter(email__iexact=email, status=CandidateStatus.ACTIVE).first()
        if cand is None:
            return OtpResult(False, error="invalid")
        cand.last_login_at = now
        cand.save(update_fields=["last_login_at", "updated_at"])
        return OtpResult(True, candidate=cand)


# --------------------------------------------------------------------------- sessions
def start_session(candidate: Candidate, request) -> tuple[CandidateSession, str]:
    raw = new_token(32)
    from apps.core.security import hash_token

    sess = CandidateSession.objects.create(
        candidate=candidate, refresh_token_hash=hash_token(raw), ip=ratelimit.client_ip(request) or None,
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:400],
        expires_at=timezone.now() + timedelta(days=settings.CANDIDATE_SESSION_DAYS), last_seen_at=timezone.now())
    return sess, raw


def set_session_cookie(response, raw_token: str) -> None:
    response.set_cookie(
        settings.CANDIDATE_COOKIE_NAME, raw_token, max_age=settings.CANDIDATE_SESSION_DAYS * 86400,
        httponly=True, samesite="Lax", secure=settings.SESSION_COOKIE_SECURE, path="/")


def clear_session_cookie(response) -> None:
    response.delete_cookie(settings.CANDIDATE_COOKIE_NAME, path="/", samesite="Lax")


def revoke_session(sess: CandidateSession | None) -> None:
    if sess is not None and sess.revoked_at is None:
        sess.revoked_at = timezone.now()
        sess.save(update_fields=["revoked_at", "updated_at"])


def revoke_all_sessions(candidate: Candidate) -> int:
    return CandidateSession.objects.filter(candidate=candidate, revoked_at__isnull=True).update(
        revoked_at=timezone.now())


# --------------------------------------------------------------------------- account deletion (SHR-04)
def request_deletion(candidate: Candidate) -> None:
    """Mark for deletion, end every session, stop every share link, then queue the removal job."""
    from apps.sharing.models import ReportShare

    now = timezone.now()
    candidate.status = CandidateStatus.DELETION_REQUESTED
    candidate.deletion_requested_at = now
    candidate.save(update_fields=["status", "deletion_requested_at", "updated_at"])
    revoke_all_sessions(candidate)
    ReportShare.objects.filter(candidate=candidate, revoked_at__isnull=True).update(
        enabled=False, revoked_at=now, revoked_reason="deleted")
    from .tasks import process_deletions_task

    transaction.on_commit(lambda: process_deletions_task.delay())


def _anonymise_in_schema(candidate_id, bucket: str) -> dict:
    """Runs inside a client schema_context. Removes personal data tied to candidate_id."""
    from apps.core.storage import TenantStorage
    from apps.hiring.models import OrgCandidate
    from apps.testing.models import Attempt, AttemptSession, Consent, ProctoringEvent

    storage = TenantStorage(bucket)
    now = timezone.now()
    stats = {"org_candidates": 0, "attempts": 0}
    for oc in OrgCandidate.objects.filter(candidate_id=candidate_id, anonymised_at__isnull=True):
        if oc.resume_path:
            try:
                storage.delete(oc.resume_path)
            except Exception:  # noqa: BLE001
                log.warning("resume delete failed for org candidate %s", oc.pk)
        oc.name = "Deleted candidate"
        oc.email = f"deleted+{oc.pk.hex}@anonymised.invalid"
        oc.phone = ""
        oc.location = ""
        oc.current_title = ""
        oc.resume_path = ""
        oc.resume_filename = ""
        oc.resume_text = ""
        oc.resume_sha256 = ""
        oc.parsed = {}
        oc.embedding = None
        oc.notes = ""
        oc.anonymised_at = now
        oc.save()
        stats["org_candidates"] += 1
    for att in Attempt.objects.filter(candidate_id=candidate_id):
        try:
            storage.delete_prefix(f"proctoring/{att.pk}/")
        except Exception:  # noqa: BLE001
            log.warning("media delete failed for attempt %s", att.pk)
        ProctoringEvent.objects.filter(attempt=att).exclude(snapshot_path="").update(snapshot_path="")
        ProctoringEvent.objects.filter(attempt=att, type="ip_change").update(detail={})
        AttemptSession.objects.filter(attempt=att).update(ip=None, user_agent="", device_fingerprint="")
        att.reference_photo_path = ""
        att.start_ip = None
        att.last_ip = None
        att.media_deleted_at = att.media_deleted_at or now
        att.save(update_fields=["reference_photo_path", "start_ip", "last_ip", "media_deleted_at", "updated_at"])
        stats["attempts"] += 1
    Consent.objects.filter(candidate_id=candidate_id).update(ip=None, user_agent="")
    return stats


def process_deletions(candidate_ids=None) -> int:
    """Remove personal data of every candidate who asked for deletion, in every client schema. Idempotent."""
    from django_tenants.utils import schema_context, schema_exists

    from apps.sharing.models import ReportShare
    from apps.tenancy.models import Client

    qs = Candidate.objects.filter(status=CandidateStatus.DELETION_REQUESTED)
    if candidate_ids:
        qs = qs.filter(pk__in=candidate_ids)
    done = 0
    clients = list(Client.objects.exclude(schema_name="public"))
    for cand in qs:
        email = cand.email
        try:
            for client in clients:
                if not schema_exists(client.schema_name):
                    continue
                with schema_context(client.schema_name):
                    _anonymise_in_schema(cand.pk, client.storage_bucket or f"pmx-{client.slug}")
        except Exception:  # noqa: BLE001 - retried on the next run
            log.exception("candidate deletion failed for %s", cand.pk)
            continue
        with transaction.atomic():
            ReportShare.objects.filter(candidate=cand).update(
                enabled=False, snapshot={}, revoked_at=timezone.now(), revoked_reason="deleted")
            CandidateInvitationIndex.objects.filter(candidate=cand).delete()
            CandidateSession.objects.filter(candidate=cand).delete()
            CandidateOtp.objects.filter(email__iexact=email).delete()
            cand.email = f"deleted+{cand.pk.hex}@deleted.invalid"
            cand.name = ""
            cand.phone = ""
            cand.status = CandidateStatus.DELETED
            cand.deleted_at = timezone.now()
            cand.save()
        send_email(email, _("Your Pramanix account has been deleted"), "candidate_account_deleted", {},
                   language=cand.preferred_language or None)
        done += 1
    return done
