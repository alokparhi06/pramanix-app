"""Internal API /internal/v1/ (v2 doc 8): HMAC, skew, IP allowlist, idempotency, tenant lifecycle."""
from __future__ import annotations

import time
import uuid

import pytest
from django.test import Client as HttpClient
from django_tenants.utils import schema_context, schema_exists

from apps.control_link import signing
from apps.control_link.models import ControlOutbox
from apps.tenancy.models import Client, Domain, InternalJob, SupportSession


# --------------------------------------------------------------------------- signing helper
def test_sign_and_verify_roundtrip():
    h = signing.signed_headers("k", "POST", "/internal/v1/tenants", b'{"a":1}', job_id="j1", timestamp=1000)
    ok, reason = signing.verify("k", "POST", "/internal/v1/tenants", h[signing.HEADER_TIMESTAMP], b'{"a":1}',
                                h[signing.HEADER_SIGNATURE], now=1100)
    assert ok and reason == "ok"
    assert signing.verify("k", "POST", "/internal/v1/tenants", "1000", b'{"a":2}', h[signing.HEADER_SIGNATURE],
                          now=1100) == (False, "bad_signature")
    assert signing.verify("k", "POST", "/internal/v1/tenants", "1000", b'{"a":1}', h[signing.HEADER_SIGNATURE],
                          now=2000) == (False, "stale")
    assert signing.verify("other", "POST", "/internal/v1/tenants", "1000", b'{"a":1}',
                          h[signing.HEADER_SIGNATURE], now=1100)[1] == "bad_signature"
    assert signing.verify("k", "POST", "/x", None, b"", "abc")[1] == "missing"


# --------------------------------------------------------------------------- auth
def test_valid_signature_reads_status(api):
    r = api.call("GET", "/internal/v1/tenants/acme")
    assert r.status_code == 200, r.content
    data = r.json()
    assert data["slug"] == "acme" and data["status"] == "active" and data["schema_exists"] is True
    assert "acme.localhost" in data["domains"]


def test_invalid_signature_refused(api):
    r = api.call("GET", "/internal/v1/tenants/acme", signature="0" * 64)
    assert r.status_code == 401 and r.json()["error"] == "bad_signature"


def test_unsigned_request_refused(db):
    r = HttpClient(HTTP_HOST="localhost").get("/internal/v1/tenants/acme")
    assert r.status_code == 401 and r.json()["error"] == "missing"


def test_wrong_key_refused(db):
    from tests.platform.conftest import InternalApi

    r = InternalApi(key="not-the-key").post("/internal/v1/tenants/acme/suspend", {})
    assert r.status_code == 401
    assert Client.objects.get(slug="acme").status == "active"


def test_stale_timestamp_refused(api):
    r = api.post("/internal/v1/tenants/acme/suspend", {}, timestamp=int(time.time()) - 301)
    assert r.status_code == 401 and r.json()["error"] == "stale"
    r = api.post("/internal/v1/tenants/acme/suspend", {}, timestamp=int(time.time()) + 3600)
    assert r.status_code == 401
    assert Client.objects.get(slug="acme").status == "active"


def test_ip_not_allowed(api):
    r = api.call("GET", "/internal/v1/tenants/acme", remote_addr="203.0.113.9")
    assert r.status_code == 403 and r.json()["error"] == "ip_not_allowed"


def test_ip_allowlist_cidr(settings):
    from apps.control_link.views_internal import ip_allowed

    settings.INTERNAL_API_ALLOWED_IPS = ["10.0.0.0/24", "::1"]
    assert ip_allowed("10.0.0.7") and ip_allowed("::1")
    assert not ip_allowed("10.0.1.7") and not ip_allowed("garbage")


def test_missing_job_id_on_write(api):
    r = api.call("POST", "/internal/v1/tenants/acme/suspend", {}, job_id=" ")
    assert r.status_code == 400 and r.json()["error"] == "missing_job_id"


def test_unknown_tenant_404(api):
    assert api.call("GET", "/internal/v1/tenants/nope").status_code == 404
    assert api.post("/internal/v1/tenants/nope/suspend", {}).status_code == 404


# --------------------------------------------------------------------------- idempotency
def test_job_id_replay_returns_stored_response(api):
    job = str(uuid.uuid4())
    r1 = api.post("/internal/v1/tenants/acme/suspend", {"reason": "unpaid"}, job_id=job)
    assert r1.status_code == 200 and r1.json()["status"] == "suspended"
    Client.objects.filter(slug="acme").update(status="active")  # changed meanwhile; replay must not re-run
    r2 = api.post("/internal/v1/tenants/acme/suspend", {"reason": "unpaid"}, job_id=job)
    assert r2.status_code == 200 and r2.json()["replayed"] is True
    assert r2.json()["status"] == "suspended"
    assert Client.objects.get(slug="acme").status == "active"
    assert InternalJob.objects.filter(job_id=job, status="done").count() == 1


def test_job_id_reused_for_other_operation_conflicts(api):
    job = str(uuid.uuid4())
    assert api.post("/internal/v1/tenants/acme/suspend", {}, job_id=job).status_code == 200
    r = api.post("/internal/v1/tenants/acme/reactivate", {}, job_id=job)
    assert r.status_code == 409 and r.json()["error"] == "job_id_reused"


def test_failed_job_can_be_retried(api):
    job = str(uuid.uuid4())
    r = api.post("/internal/v1/tenants/acme/org-admin", {"email": "x@acme.test"}, job_id=job)
    assert r.status_code == 400
    assert InternalJob.objects.get(job_id=job).status == "failed"
    r = api.post("/internal/v1/tenants/acme/org-admin", {"email": "x@acme.test", "name": "X"}, job_id=job)
    assert r.status_code == 201 and r.json()["temp_password"]


# --------------------------------------------------------------------------- lifecycle
def test_create_tenant_creates_schema_domain_and_audit(api):
    job = str(uuid.uuid4())
    ctid = str(uuid.uuid4())
    body = {"slug": "gamma", "name": "Gamma Inc", "plan_code": "growth", "limits": {"hr_seats": 5},
            "control_tenant_id": ctid, "default_language": "fr"}
    r = api.post("/internal/v1/tenants", body, job_id=job)
    assert r.status_code == 201, r.content
    data = r.json()
    assert data["created"] is True and data["status"] == "active" and data["schema_version"]
    client = Client.objects.get(slug="gamma")
    assert schema_exists(client.schema_name) and client.schema_name == "t_gamma"
    assert str(client.control_tenant_id) == ctid and client.limits == {"hr_seats": 5}
    assert Domain.objects.filter(domain="gamma.localhost", tenant=client).exists()
    with schema_context(client.schema_name):
        from apps.audit.models import AuditLog
        from apps.org.models import OrgSettings

        assert OrgSettings.get_solo().default_language == "fr"
        assert AuditLog.objects.filter(action="tenant.provisioned", actor_type="control").exists()
    assert ControlOutbox.objects.filter(type="tenant_status", payload__slug="gamma").exists()
    # same slug, new job id: idempotent by slug
    r2 = api.post("/internal/v1/tenants", body)
    assert r2.status_code == 200 and r2.json()["created"] is False
    # replay of the original job
    r3 = api.post("/internal/v1/tenants", body, job_id=job)
    assert r3.status_code == 201 and r3.json()["replayed"] is True


def test_create_tenant_rejects_bad_slug(api):
    r = api.post("/internal/v1/tenants", {"slug": "admin", "name": "Nope"})
    assert r.status_code == 400 and r.json()["error"] == "provisioning_error"
    r = api.post("/internal/v1/tenants", {"slug": "ok-slug"})
    assert r.status_code == 400 and r.json()["error"] == "missing_fields"


def test_invalid_json_body(api):
    r = api.http.generic("POST", "/internal/v1/tenants", b"{nope", content_type="application/json",
                         headers=signing.signed_headers("dev-internal-key", "POST", "/internal/v1/tenants", b"{nope"))
    assert r.status_code == 400 and r.json()["error"] == "invalid_json"


def test_org_admin_password_once_then_null(api):
    job = str(uuid.uuid4())
    body = {"email": "Owner@Acme.test", "name": "Olivia Owner"}
    r1 = api.post("/internal/v1/tenants/acme/org-admin", body, job_id=job)
    assert r1.status_code == 201
    pw = r1.json()["temp_password"]
    assert pw and len(pw) >= 10
    # replay of the same job: password is never stored, so it comes back as null
    r2 = api.post("/internal/v1/tenants/acme/org-admin", body, job_id=job)
    assert r2.json()["temp_password"] is None and r2.json()["replayed"] is True
    assert pw not in str(InternalJob.objects.get(job_id=job).response)
    # new job for the same user: idempotent, no new password
    r3 = api.post("/internal/v1/tenants/acme/org-admin", body)
    assert r3.status_code == 200 and r3.json()["temp_password"] is None and r3.json()["created"] is False
    with schema_context("t_acme"):
        from apps.accounts.models import User
        from apps.audit.models import AuditLog

        user = User.objects.get(email="owner@acme.test")
        assert user.role == "org_admin" and user.must_change_password
        assert AuditLog.objects.filter(action="tenant.org_admin_created", actor_type="control").exists()
        assert not any(pw in str(a.detail) for a in AuditLog.objects.all())


def test_suspended_tenant_host_returns_503(api):
    assert HttpClient(HTTP_HOST="beta.localhost").get("/accounts/login/").status_code == 200
    r = api.post("/internal/v1/tenants/beta/suspend", {"reason": "test"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert HttpClient(HTTP_HOST="beta.localhost").get("/accounts/login/").status_code == 503
    with schema_context("t_beta"):
        from apps.audit.models import AuditLog

        assert AuditLog.objects.filter(action="tenant.status.suspended", actor_type="control").exists()
    r = api.post("/internal/v1/tenants/beta/reactivate", {})
    assert r.json()["status"] == "active"
    assert HttpClient(HTTP_HOST="beta.localhost").get("/accounts/login/").status_code == 200


def test_close_sets_drop_after_and_blocks_reactivate(api):
    r = api.post("/internal/v1/tenants/beta/close", {})
    assert r.status_code == 200 and r.json()["status"] == "closed" and r.json()["drop_after"]
    r = api.post("/internal/v1/tenants/beta/reactivate", {})
    assert r.status_code == 400


def test_plan_change(api):
    r = api.call("PUT", "/internal/v1/tenants/acme/plan", {"plan_code": "scale", "limits": {"hr_seats": 50}})
    assert r.status_code == 200
    c = Client.objects.get(slug="acme")
    assert c.plan_code == "scale" and c.limits == {"hr_seats": 50}
    assert api.post("/internal/v1/tenants/acme/plan", {"plan_code": "x"}).status_code == 405


def test_support_access_token_once(api):
    job = str(uuid.uuid4())
    body = {"slug": "acme", "admin_email": "sup@praamit.test", "reason": "Ticket 42", "minutes": 30}
    r = api.post("/internal/v1/support-access", body, job_id=job)
    assert r.status_code == 201, r.content
    data = r.json()
    assert data["token"] and data["entry_url"].endswith(f"/support/enter/{data['token']}/")
    assert data["entry_url"].startswith("http://acme.localhost")
    s = SupportSession.objects.get(pk=data["support_session_id"])
    assert s.token_hash != data["token"] and s.is_live
    replay = api.post("/internal/v1/support-access", body, job_id=job).json()
    assert replay["token"] is None and replay["entry_url"] is None


@pytest.mark.parametrize("path", ["/internal/v1/tenants/acme/suspend", "/internal/v1/support-access"])
def test_tenant_host_does_not_serve_internal_api(path, api):
    headers = signing.signed_headers("dev-internal-key", "POST", path, b"{}")
    r = HttpClient(HTTP_HOST="acme.localhost").post(path, b"{}", content_type="application/json", headers=headers)
    assert r.status_code in (302, 404)
    assert Client.objects.get(slug="acme").status == "active"
