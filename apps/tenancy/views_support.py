"""Support mode views: one-time entry and the read-only tenant health overview (v2 doc 9)."""
from __future__ import annotations

from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.security import hash_token

from . import support
from .models import SupportSession

RECENT_AUDIT_ROWS = 25


def _audit(request, action: str, detail: dict | None = None) -> None:
    from apps.audit.services import audit

    s = request.support_session
    audit(request, action, None, {"support_session_id": str(s.pk), **(detail or {})}, actor_type="support",
          actor_email=s.admin_email, entity_type="support_sessions", entity_id=str(s.pk))


def support_required(view):
    """Only GET/HEAD; requires a live support session for this tenant; audits every view."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.method not in support.SAFE_METHODS:
            raise PermissionDenied("support_read_only")
        session = support.current_support_session(request)
        if session is None:
            raise PermissionDenied("support_session_required")
        request.support_session = session
        support.touch(session)
        _audit(request, "support.view", {"path": request.path[:200]})
        return view(request, *args, **kwargs)

    return wrapper


def enter(request, token: str):
    """GET /support/enter/<token>/ — the token is single-use and bound to this tenant."""
    if request.method not in support.SAFE_METHODS:
        raise PermissionDenied("support_read_only")
    tenant = connection.tenant
    session = SupportSession.objects.filter(token_hash=hash_token(token), client_id=tenant.pk).first()
    if session is None or not session.is_live or session.last_used_at is not None:
        raise Http404
    session.last_used_at = timezone.now()
    session.save(update_fields=["last_used_at", "updated_at"])
    request.session.cycle_key()
    request.session[support.SESSION_KEY] = str(session.pk)
    request.session.set_expiry(max(60, int((session.ends_at - timezone.now()).total_seconds())))
    request.support_session = session
    _audit(request, "support.session_entered", {"reason": session.reason[:500]})
    return redirect("support:overview")


@support_required
def exit_support(request):
    _audit(request, "support.session_left")
    support.end(request)
    return render(request, "tenancy/support_ended.html")


def _counts(qs, field: str) -> dict:
    return {row[field]: row["n"] for row in qs.values(field).annotate(n=Count("pk")).order_by()}


@support_required
def overview(request):
    from apps.accounts.models import User
    from apps.ai.models import LlmCall
    from apps.assessments.models import Assessment, Invitation
    from apps.audit.models import AuditLog
    from apps.hiring.models import JobDescription, OrgCandidate
    from apps.org.models import LlmConfig, OrgSettings
    from apps.testing.models import Attempt

    month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    users = _counts(User.objects.all(), "status")
    invitations = _counts(Invitation.objects.all(), "status")
    attempts = _counts(Attempt.objects.all(), "status")
    assessments = _counts(Assessment.objects.all(), "status")
    llm_month = LlmCall.objects.filter(created_at__gte=month_start)
    stats = [
        (_("Staff users"), "users", sum(users.values()), users),
        (_("Job descriptions"), "briefcase", JobDescription.objects.count(), {}),
        (_("Candidates"), "user", OrgCandidate.objects.count(), {}),
        (_("Assessments"), "clipboard-check", sum(assessments.values()), assessments),
        (_("Invitations"), "send", sum(invitations.values()), invitations),
        (_("Attempts"), "activity", sum(attempts.values()), attempts),
    ]
    ctx = {
        "support_session": request.support_session,
        "tenant": connection.tenant,
        "stats": stats,
        "llm_calls_month": llm_month.count(),
        "llm_errors_month": llm_month.exclude(outcome="ok").count(),
        "audit_rows": AuditLog.objects.only("created_at", "actor_type", "action", "entity_type")[:RECENT_AUDIT_ROWS],
        "org": OrgSettings.get_solo(),
        "llm": LlmConfig.get_solo(),
    }
    return render(request, "tenancy/support_overview.html", ctx)
