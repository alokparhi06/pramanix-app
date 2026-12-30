"""Client schema: Org Admin and HR users, invites and password resets (v2 doc 7.2, PRD ACC-01..10)."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import BaseModel, CIEmailField, choice_check


class Role(models.TextChoices):
    ORG_ADMIN = "org_admin", "Org Admin"
    HR = "hr", "HR"


class UserStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    DEACTIVATED = "deactivated", "Deactivated"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, name, role=Role.HR, password=None, **extra):
        user = self.model(email=self.normalize_email(email).lower(), name=name, role=role, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user


class User(AbstractBaseUser, BaseModel):
    email = CIEmailField(unique=True)
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.HR)
    status = models.CharField(max_length=20, choices=UserStatus.choices, default=UserStatus.ACTIVE)
    password = models.CharField(max_length=255, db_column="password_hash")
    last_login = models.DateTimeField(null=True, blank=True, db_column="last_login_at")
    failed_logins = models.PositiveSmallIntegerField(default=0, db_default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    must_change_password = models.BooleanField(default=True, db_default=True)
    temp_password_expires_at = models.DateTimeField(null=True, blank=True)
    password_changed_at = models.DateTimeField(null=True, blank=True)
    auth_version = models.PositiveIntegerField(default=1, db_default=1)  # bump => every session ends (ACC-06)
    preferred_language = models.CharField(max_length=15, blank=True, default="")
    title = models.CharField(max_length=120, blank=True, default="")
    totp_secret_enc = models.TextField(blank=True, default="")
    totp_enabled = models.BooleanField(default=False)
    invited_at = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["name"]
    objects = UserManager()

    class Meta:
        db_table = "users"
        ordering = ["name"]
        constraints = [
            choice_check("role", Role, "users_role_chk"),
            choice_check("status", UserStatus, "users_status_chk"),
        ]

    def __str__(self) -> str:
        return f"{self.name} <{self.email}>"

    # Django admin/permission compatibility (no PermissionsMixin; access is role based)
    is_staff = False
    is_superuser = False

    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return self.status == UserStatus.ACTIVE

    @property
    def is_org_admin(self) -> bool:
        return self.role == Role.ORG_ADMIN

    @property
    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def has_perm(self, perm, obj=None) -> bool:
        return False

    def has_module_perms(self, app_label) -> bool:
        return False

    def set_temporary_password(self, raw: str) -> None:
        self.set_password(raw)
        self.must_change_password = True
        self.temp_password_expires_at = timezone.now() + timedelta(hours=settings.STAFF_TEMP_PASSWORD_HOURS)
        self.failed_logins = 0
        self.locked_until = None
        self.auth_version += 1

    def set_permanent_password(self, raw: str) -> None:
        self.set_password(raw)
        self.must_change_password = False
        self.temp_password_expires_at = None
        self.password_changed_at = timezone.now()
        self.auth_version += 1


class UserInvite(BaseModel):
    email = CIEmailField()
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.HR)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "user_invites"
        constraints = [
            choice_check("role", Role, "user_invites_role_chk"),
            models.UniqueConstraint(
                fields=["email"], condition=Q(accepted_at__isnull=True, revoked_at__isnull=True),
                name="user_invites_open_email_uniq",
            ),
        ]


class PasswordReset(BaseModel):
    """One-time reset link, hashed at rest, 30 minutes (ACC-05)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_resets")
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    requested_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        db_table = "password_resets"
