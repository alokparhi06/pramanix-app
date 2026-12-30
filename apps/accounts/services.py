"""User lifecycle rules shared by views, internal API and management commands."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.emails import send_email
from apps.core.security import hash_token, new_token, temp_password
from apps.core.urls_util import tenant_url

from .models import PasswordReset, Role, User, UserInvite, UserStatus


def ensure_another_active_admin(user: User) -> None:
    """ACC-08: an organisation keeps at least one active Org Admin."""
    if user.role == Role.ORG_ADMIN and user.status == UserStatus.ACTIVE:
        others = User.objects.filter(role=Role.ORG_ADMIN, status=UserStatus.ACTIVE).exclude(pk=user.pk)
        if not others.exists():
            raise ValidationError(_("The organisation must keep at least one active Org Admin."))


@transaction.atomic
def create_user_with_temp_password(email: str, name: str, role: str, created_by: User | None = None) -> tuple[User, str]:
    """ACC-02: generated temporary password, shown once, valid 24 hours."""
    raw = temp_password()
    user = User(email=email.strip().lower(), name=name.strip(), role=role, status=UserStatus.ACTIVE,
                created_by=created_by, invited_at=timezone.now())
    user.set_temporary_password(raw)
    user.save()
    return user, raw


@transaction.atomic
def reset_to_temp_password(user: User) -> str:
    raw = temp_password()
    user.set_temporary_password(raw)
    user.save()
    return raw


def deactivate(user: User) -> None:
    ensure_another_active_admin(user)
    user.status = UserStatus.DEACTIVATED
    user.deactivated_at = timezone.now()
    user.auth_version += 1
    user.save(update_fields=["status", "deactivated_at", "auth_version", "updated_at"])


def reactivate(user: User) -> None:
    user.status = UserStatus.ACTIVE
    user.deactivated_at = None
    user.save(update_fields=["status", "deactivated_at", "updated_at"])


def change_role(user: User, role: str) -> None:
    if user.role != role:
        if user.role == Role.ORG_ADMIN:
            ensure_another_active_admin(user)
        user.role = role
        user.auth_version += 1
        user.save(update_fields=["role", "auth_version", "updated_at"])


def start_password_reset(email: str, ip: str | None) -> None:
    """ACC-05: one-time link valid 30 minutes. Silent when the email is unknown (no enumeration)."""
    user = User.objects.filter(email__iexact=email.strip(), status=UserStatus.ACTIVE).first()
    if not user:
        return
    token = new_token()
    PasswordReset.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
    PasswordReset.objects.create(user=user, token_hash=hash_token(token), requested_ip=ip or None,
                                 expires_at=timezone.now() + timedelta(minutes=settings.STAFF_RESET_LINK_MINUTES))
    from django.urls import reverse

    link = tenant_url(connection.tenant.slug, reverse("accounts:reset", kwargs={"token": token}))
    send_email(user.email, _("Reset your Pramanix password"), "password_reset",
               {"user": user, "link": link, "minutes": settings.STAFF_RESET_LINK_MINUTES},
               language=user.preferred_language or None)


def find_reset(token: str) -> PasswordReset | None:
    return (PasswordReset.objects.select_related("user")
            .filter(token_hash=hash_token(token), used_at__isnull=True, expires_at__gt=timezone.now()).first())


@transaction.atomic
def create_invite(email: str, name: str, role: str, invited_by: User) -> tuple[UserInvite, str]:
    token = new_token()
    UserInvite.objects.filter(email__iexact=email, accepted_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=timezone.now())
    invite = UserInvite.objects.create(email=email.lower(), name=name, role=role, invited_by=invited_by,
                                       token_hash=hash_token(token), expires_at=timezone.now() + timedelta(days=7))
    from django.urls import reverse

    link = tenant_url(connection.tenant.slug, reverse("accounts:accept_invite", kwargs={"token": token}))
    send_email(email, _("You are invited to Pramanix"), "user_invite",
               {"invite": invite, "link": link, "inviter": invited_by})
    return invite, link
