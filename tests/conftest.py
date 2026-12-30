"""Shared pytest fixtures.

Two tenants (acme, beta) are created once per test session so isolation can be tested.
Tests run inside a transaction that is rolled back, so data does not leak between tests.

    staff_client(user) -> django test Client on <slug>.localhost, signed in as that user
"""
from __future__ import annotations

import base64
import hashlib
import time

import pytest
from django.test import Client as HttpClient
from django_tenants.utils import schema_context


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    from apps.tenancy import services

    with django_db_blocker.unblock():
        services.ensure_public_client()
        for slug, name in [("acme", "Acme Ltd"), ("beta", "Beta Corp")]:
            services.create_client(slug, name)
    yield


@pytest.fixture
def tenant(db):
    from apps.tenancy.models import Client

    t = Client.objects.get(slug="acme")
    with schema_context(t.schema_name):
        yield t


@pytest.fixture
def other_tenant(db):
    from apps.tenancy.models import Client

    return Client.objects.get(slug="beta")


def _make_user(email, name, role, password="Passw0rd!x"):
    from apps.accounts.models import User

    user = User(email=email, name=name, role=role)
    user.set_permanent_password(password)
    user.save()
    return user


@pytest.fixture
def admin_user(tenant):
    return _make_user("admin@acme.test", "Ada Admin", "org_admin")


@pytest.fixture
def hr_user(tenant):
    return _make_user("hr@acme.test", "Hari HR", "hr")


@pytest.fixture
def make_user(tenant):
    return _make_user


@pytest.fixture
def staff_client(tenant):
    """Factory: staff_client(user) returns a signed-in test client for the user's tenant host."""

    def factory(user, slug: str | None = None):
        from apps.accounts.middleware import SESSION_ROLE_KEY, SESSION_SEEN_KEY, SESSION_VERSION_KEY

        c = HttpClient(HTTP_HOST=f"{slug or tenant.slug}.localhost")
        c.force_login(user, backend="apps.accounts.backends.StaffAuthBackend")
        s = c.session
        s[SESSION_VERSION_KEY] = user.auth_version
        s[SESSION_ROLE_KEY] = user.role
        s[SESSION_SEEN_KEY] = int(time.time())
        s.save()
        return c

    return factory


@pytest.fixture
def public_client(db):
    return HttpClient(HTTP_HOST="localhost")


@pytest.fixture
def anon_tenant_client(tenant):
    return HttpClient(HTTP_HOST=f"{tenant.slug}.localhost")


@pytest.fixture(autouse=True)
def _clear_cache():
    from django.core.cache import cache

    cache.clear()
    yield


@pytest.fixture(autouse=True)
def _master_key(settings):
    settings.PRAMANIX_MASTER_KEY = base64.b64encode(hashlib.sha256(b"pramanix-tests").digest()).decode()
    yield
