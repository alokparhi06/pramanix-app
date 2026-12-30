"""Staff authentication: email + password on the tenant subdomain, with lockout (ACC-03..05)."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.backends import BaseBackend
from django.db import connection
from django.utils import timezone

from .models import User, UserStatus


class LoginResult:
    OK = "ok"
    INVALID = "invalid"
    LOCKED = "locked"
    TEMP_EXPIRED = "temp_expired"


def authenticate_staff(email: str, password: str) -> tuple[str, User | None]:
    """Return (outcome, user). Never reveals whether the email exists: callers show one generic message
    for INVALID; LOCKED is only reported for a correct email (the account owner learns of the lock)."""
    tenant = getattr(connection, "tenant", None)
    if tenant is None or tenant.schema_name == "public":
        return LoginResult.INVALID, None
    user = User.objects.filter(email__iexact=(email or "").strip()).first()
    if user is None:
        User().set_password(password or "x")  # equalise timing
        return LoginResult.INVALID, None
    now = timezone.now()
    if user.is_locked:
        return LoginResult.LOCKED, user
    if not user.check_password(password or ""):
        user.failed_logins += 1
        fields = ["failed_logins", "updated_at"]
        if user.failed_logins >= settings.STAFF_MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=settings.STAFF_LOCKOUT_MINUTES)
            user.failed_logins = 0
            fields.append("locked_until")
            user.save(update_fields=fields)
            return LoginResult.LOCKED, user
        user.save(update_fields=fields)
        return LoginResult.INVALID, user
    if user.status != UserStatus.ACTIVE:
        return LoginResult.INVALID, user
    if user.must_change_password and user.temp_password_expires_at and user.temp_password_expires_at < now:
        return LoginResult.TEMP_EXPIRED, user
    user.failed_logins = 0
    user.locked_until = None
    user.last_login = now
    user.save(update_fields=["failed_logins", "locked_until", "last_login", "updated_at"])
    return LoginResult.OK, user


class StaffAuthBackend(BaseBackend):
    def authenticate(self, request, email=None, password=None, **kwargs):
        outcome, user = authenticate_staff(email, password)
        return user if outcome == LoginResult.OK else None

    def get_user(self, user_id):
        tenant = getattr(connection, "tenant", None)
        if tenant is None or tenant.schema_name == "public":
            return None
        return User.objects.filter(pk=user_id, status=UserStatus.ACTIVE).first()
