"""Read-only support mode (v2 doc 9): a SupportSession opened by the Product Admin, entered with a one-time token.

Support mode never signs in as a staff user. The Django session only carries the SupportSession id.
"""
from __future__ import annotations

from django.db import connection
from django.utils import timezone

from .models import SupportSession

SESSION_KEY = "_pmx_support_session"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def current_support_session(request) -> SupportSession | None:
    """The live SupportSession bound to this browser session for the current tenant, else None.

    Clears the session key when the support session has ended, been revoked or belongs to another tenant.
    """
    sid = request.session.get(SESSION_KEY) if hasattr(request, "session") else None
    if not sid:
        return None
    tenant = getattr(connection, "tenant", None)
    session = SupportSession.objects.filter(pk=sid).select_related("client").first()
    if session is None or tenant is None or session.client_id != tenant.pk or not session.is_live:
        request.session.pop(SESSION_KEY, None)
        return None
    return session


def end(request) -> None:
    request.session.pop(SESSION_KEY, None)


def touch(session: SupportSession) -> None:
    session.last_used_at = timezone.now()
    session.save(update_fields=["last_used_at", "updated_at"])
