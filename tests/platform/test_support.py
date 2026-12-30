"""Read-only support access (v2 doc 9)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.test import Client as HttpClient
from django.utils import timezone
from django_tenants.utils import schema_context

from apps.tenancy import ops
from apps.tenancy.models import SupportSession


@pytest.fixture
def support(db):
    session, raw, url = ops.open_support_session("acme", admin_email="sup@praamit.test", reason="Ticket 42",
                                                 minutes=30)
    return session, raw


def _enter(raw, host="acme.localhost"):
    c = HttpClient(HTTP_HOST=host)
    r = c.get(f"/support/enter/{raw}/")
    return c, r


def test_support_entry_and_read_only(support):
    session, raw = support
    c, r = _enter(raw)
    assert r.status_code == 302 and r["Location"] == "/support/"
    r = c.get("/support/")
    assert r.status_code == 200
    assert b"Read-only support access" in r.content and b"Organisation settings" in r.content
    # no staff login happens
    assert "_auth_user_id" not in c.session
    # every non-GET is refused
    assert c.post("/support/").status_code == 403
    assert c.post("/support/exit/").status_code == 403
    assert c.put("/support/").status_code == 403
    with schema_context("t_acme"):
        from apps.audit.models import AuditLog

        actions = set(AuditLog.objects.filter(actor_type="support").values_list("action", flat=True))
        assert {"support.session_entered", "support.view"} <= actions
        assert AuditLog.objects.filter(action="support.session_opened", actor_type="control").exists()


def test_token_is_single_use(support):
    _, raw = support
    _enter(raw)
    _, r = _enter(raw)
    assert r.status_code == 404


def test_overview_without_session_forbidden(anon_tenant_client):
    assert anon_tenant_client.get("/support/").status_code == 403


def test_token_bound_to_its_tenant(support):
    _, raw = support
    _, r = _enter(raw, host="beta.localhost")
    assert r.status_code == 404


def test_session_ends_at_expiry_and_revocation(support):
    session, raw = support
    c, _ = _enter(raw)
    assert c.get("/support/").status_code == 200
    SupportSession.objects.filter(pk=session.pk).update(ends_at=timezone.now() - timedelta(seconds=1))
    assert c.get("/support/").status_code == 403


def test_revoked_session_ends(support, api):
    session, raw = support
    c, _ = _enter(raw)
    r = api.post(f"/internal/v1/support-access/{session.pk}/revoke", {})
    assert r.status_code == 200
    assert c.get("/support/").status_code == 403


def test_support_mode_middleware_blocks_writes_anywhere(support, rf):
    from django.contrib.sessions.backends.db import SessionStore
    from django.core.exceptions import PermissionDenied
    from django.db import connection
    from django.http import HttpResponse

    from apps.tenancy.middleware import SupportReadOnlyMiddleware
    from apps.tenancy.models import Client
    from apps.tenancy.support import SESSION_KEY

    session, _ = support
    mw = SupportReadOnlyMiddleware(lambda req: HttpResponse("ok"))
    connection.set_tenant(Client.objects.get(slug="acme"))
    try:
        req = rf.post("/jds/new/")
        req.session = SessionStore()
        req.session[SESSION_KEY] = str(session.pk)
        with pytest.raises(PermissionDenied):
            mw(req)
        req = rf.get("/jds/")
        req.session = SessionStore()
        req.session[SESSION_KEY] = str(session.pk)
        assert mw(req).status_code == 200
    finally:
        connection.set_schema_to_public()
