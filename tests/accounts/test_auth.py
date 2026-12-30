"""AUTH-001..013 acceptance tests."""
from datetime import timedelta

import pytest
from django.test import Client as HttpClient
from django.utils import timezone
from django_tenants.utils import schema_context

from apps.accounts.models import User


def login(c, email, pw):
    return c.post("/accounts/login/", {"email": email, "password": pw})


def test_login_ok_and_dashboard(anon_tenant_client, admin_user):
    r = login(anon_tenant_client, "admin@acme.test", "Passw0rd!x")
    assert r.status_code == 302 and r["Location"] == "/"


def test_generic_error_for_unknown_email(anon_tenant_client, admin_user):
    r = login(anon_tenant_client, "nobody@acme.test", "whatever123")
    assert b"not correct" in r.content


def test_lockout_after_five_failures(anon_tenant_client, admin_user):
    for _ in range(4):
        login(anon_tenant_client, "admin@acme.test", "bad-password-1")
    r = login(anon_tenant_client, "admin@acme.test", "bad-password-1")
    assert b"locked" in r.content
    r = login(anon_tenant_client, "admin@acme.test", "Passw0rd!x")
    assert r.status_code == 200  # still locked even with the right password
    admin_user.refresh_from_db()
    assert admin_user.locked_until > timezone.now()


def test_temp_password_forces_change(anon_tenant_client, tenant):
    from apps.accounts.services import create_user_with_temp_password

    user, raw = create_user_with_temp_password("new@acme.test", "New User", "hr")
    r = login(anon_tenant_client, "new@acme.test", raw)
    assert r["Location"] == "/accounts/password/"
    r = anon_tenant_client.get("/")
    assert r.status_code == 302 and r["Location"] == "/accounts/password/"
    r = anon_tenant_client.post("/accounts/password/", {"new_password": "Brand-new-pw1", "confirm_password": "Brand-new-pw1"})
    assert r.status_code == 302
    assert anon_tenant_client.get("/").status_code == 200


def test_expired_temp_password_refused(anon_tenant_client, tenant):
    from apps.accounts.services import create_user_with_temp_password

    user, raw = create_user_with_temp_password("old@acme.test", "Old", "hr")
    User.objects.filter(pk=user.pk).update(temp_password_expires_at=timezone.now() - timedelta(hours=1))
    r = login(anon_tenant_client, "old@acme.test", raw)
    assert b"expired" in r.content


def test_password_policy(anon_tenant_client, tenant):
    from apps.accounts.services import create_user_with_temp_password

    _, raw = create_user_with_temp_password("pol@acme.test", "Pol", "hr")
    login(anon_tenant_client, "pol@acme.test", raw)
    r = anon_tenant_client.post("/accounts/password/", {"new_password": "short1", "confirm_password": "short1"})
    assert r.status_code == 200 and b"10" in r.content
    r = anon_tenant_client.post("/accounts/password/", {"new_password": "nodigitshere", "confirm_password": "nodigitshere"})
    assert b"digit" in r.content


def test_deactivation_ends_session(staff_client, admin_user, hr_user):
    c = staff_client(hr_user)
    assert c.get("/").status_code == 200
    from apps.accounts.services import deactivate

    deactivate(hr_user)
    assert c.get("/").status_code == 302


def test_role_change_ends_session(staff_client, admin_user, hr_user):
    c = staff_client(hr_user)
    from apps.accounts.services import change_role

    change_role(hr_user, "org_admin")
    assert c.get("/").status_code == 302


def test_last_admin_cannot_be_deactivated(admin_user):
    from django.core.exceptions import ValidationError

    from apps.accounts.services import deactivate

    with pytest.raises(ValidationError):
        deactivate(admin_user)


def test_forgot_password_same_response(anon_tenant_client, admin_user, mailoutbox):
    r1 = anon_tenant_client.post("/accounts/password/forgot/", {"email": "admin@acme.test"})
    r2 = anon_tenant_client.post("/accounts/password/forgot/", {"email": "ghost@acme.test"})
    assert r1.status_code == r2.status_code == 200
    assert len(mailoutbox) == 1


def test_no_public_signup_route(public_client):
    for path in ["/register", "/signup", "/accounts/signup/"]:
        assert public_client.get(path).status_code == 404


def test_cross_tenant_login_refused(tenant, admin_user, other_tenant):
    c = HttpClient(HTTP_HOST="beta.localhost")
    r = login(c, "admin@acme.test", "Passw0rd!x")
    assert r.status_code == 200 and b"not correct" in r.content
    with schema_context(other_tenant.schema_name):
        assert not User.objects.filter(email="admin@acme.test").exists()
