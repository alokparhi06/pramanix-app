"""Staff sign-in, password flows, profile and team management (S04, ACC-01..09, AUTH-001..013)."""
from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.audit.services import audit
from apps.core import ratelimit
from apps.core.security import hash_token
from apps.org.models import OrgSettings

from . import services
from .backends import LoginResult, authenticate_staff
from .forms import ChangePasswordForm, ForgotPasswordForm, InviteUserForm, LoginForm, ProfileForm, SetPasswordForm
from .middleware import bind_session
from .models import Role, User, UserInvite, UserStatus
from .permissions import org_admin_required, staff_required

GENERIC_LOGIN_ERROR = "The email or password is not correct."


def _tenant_or_404():
    tenant = getattr(connection, "tenant", None)
    if tenant is None or tenant.schema_name == "public":
        raise Http404
    return tenant


def login_view(request):
    _tenant_or_404()
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        ip = ratelimit.client_ip(request)
        email = form.cleaned_data["email"].lower()
        if ratelimit.hit(f"login:{connection.schema_name}:{ip}", 30, 600):
            error = _("Too many attempts. Please wait a few minutes and try again.")
        else:
            outcome, user = authenticate_staff(email, form.cleaned_data["password"])
            if outcome == LoginResult.OK:
                login(request, user, backend="apps.accounts.backends.StaffAuthBackend")
                bind_session(request, user)
                audit(request, "auth.login", user)
                nxt = request.GET.get("next", "")
                if user.must_change_password:
                    return redirect("accounts:change_password")
                if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}):
                    return redirect(nxt)
                return redirect("dashboard")
            audit(request, "auth.login_failed", actor_type="system", actor_email=email,
                  detail={"outcome": outcome})
            if outcome == LoginResult.LOCKED:
                error = _("This account is locked for %(m)d minutes after too many attempts.") % {
                    "m": settings.STAFF_LOCKOUT_MINUTES}
            elif outcome == LoginResult.TEMP_EXPIRED:
                error = _("Your temporary password has expired. Ask your Org Admin or Pramanix support for a new one.")
            else:
                error = _(GENERIC_LOGIN_ERROR)
    return render(request, "accounts/login.html", {"form": form, "error": error,
                                                    "expired": request.GET.get("expired")})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        audit(request, "auth.logout", request.user)
    logout(request)
    return redirect("accounts:login")


@staff_required
def change_password(request):
    user = request.user
    forced = user.must_change_password
    form_cls = SetPasswordForm if forced else ChangePasswordForm
    form = form_cls(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user.set_permanent_password(form.cleaned_data["new_password"])
        user.save()
        update_session_auth_hash(request, user)
        bind_session(request, user)  # keep this session, end every other one
        audit(request, "auth.password_changed", user)
        messages.success(request, _("Your password has been updated."))
        return redirect("dashboard")
    return render(request, "accounts/change_password.html", {"form": form, "forced": forced})


def forgot_password(request):
    _tenant_or_404()
    form = ForgotPasswordForm(request.POST or None)
    sent = False
    if request.method == "POST" and form.is_valid():
        ip = ratelimit.client_ip(request)
        if not ratelimit.hit(f"forgot:{connection.schema_name}:{ip}", 10, 3600):
            services.start_password_reset(form.cleaned_data["email"], ip)
        sent = True  # same response either way
    return render(request, "accounts/forgot_password.html", {"form": form, "sent": sent})


def reset_password(request, token: str):
    _tenant_or_404()
    reset = services.find_reset(token)
    if reset is None:
        return render(request, "accounts/reset_password.html", {"invalid": True}, status=400)
    form = SetPasswordForm(reset.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = reset.user
        user.set_permanent_password(form.cleaned_data["new_password"])
        user.failed_logins, user.locked_until = 0, None
        user.save()
        reset.used_at = timezone.now()
        reset.save(update_fields=["used_at", "updated_at"])
        audit(request, "auth.password_reset", user, actor_type="user", actor_id=user.pk, actor_email=user.email)
        messages.success(request, _("Password updated. Please sign in."))
        return redirect("accounts:login")
    return render(request, "accounts/reset_password.html", {"form": form})


def accept_invite(request, token: str):
    _tenant_or_404()
    invite = UserInvite.objects.filter(token_hash=hash_token(token), accepted_at__isnull=True,
                                       revoked_at__isnull=True, expires_at__gt=timezone.now()).first()
    if invite is None:
        return render(request, "accounts/accept_invite.html", {"invalid": True}, status=400)
    probe = User(email=invite.email, name=invite.name)
    form = SetPasswordForm(probe, request.POST or None)
    if request.method == "POST" and form.is_valid():
        if User.objects.filter(email__iexact=invite.email).exists():
            messages.error(request, _("This account already exists. Please sign in."))
            return redirect("accounts:login")
        user = User(email=invite.email, name=invite.name, role=invite.role, status=UserStatus.ACTIVE,
                    created_by=invite.invited_by, invited_at=invite.created_at)
        user.set_permanent_password(form.cleaned_data["new_password"])
        user.save()
        invite.accepted_at = timezone.now()
        invite.save(update_fields=["accepted_at", "updated_at"])
        login(request, user, backend="apps.accounts.backends.StaffAuthBackend")
        bind_session(request, user)
        audit(request, "user.invite_accepted", user)
        return redirect("dashboard")
    return render(request, "accounts/accept_invite.html", {"form": form, "invite": invite})


@staff_required
def profile(request):
    org = OrgSettings.get_cached()
    form = ProfileForm(request.POST or None, instance=request.user, enabled_languages=org.enabled_languages)
    if request.method == "POST" and form.is_valid():
        form.save()
        audit(request, "user.profile_updated", request.user)
        messages.success(request, _("Profile saved."))
        return redirect("accounts:profile")
    return render(request, "accounts/profile.html", {"form": form})


# ------------------------------------------------------------------ team (Org Admin)
@org_admin_required
def user_list(request):
    users = User.objects.order_by("status", "name")
    invites = UserInvite.objects.filter(accepted_at__isnull=True, revoked_at__isnull=True,
                                        expires_at__gt=timezone.now())
    temp_pw = request.session.pop("_pmx_temp_pw", None)  # shown once
    return render(request, "accounts/user_list.html", {"users": users, "invites": invites, "temp_pw": temp_pw,
                                                       "form": InviteUserForm(), "roles": Role.choices})


@org_admin_required
def user_invite(request):
    form = InviteUserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        invite, link = services.create_invite(d["email"], d["name"], d["role"], request.user)
        audit(request, "user.invited", invite, {"email": d["email"], "role": d["role"]})
        messages.success(request, _("Invitation sent to %(email)s.") % {"email": d["email"]})
        return redirect("accounts:user_list")
    users = User.objects.order_by("status", "name")
    return render(request, "accounts/user_list.html", {"users": users, "form": form, "show_invite": True,
                                                       "roles": Role.choices})


@org_admin_required
@require_POST
def user_action(request, pk):
    user = get_object_or_404(User, pk=pk)
    action = request.POST.get("action")
    try:
        if action == "deactivate":
            if user.pk == request.user.pk:
                raise ValidationError(_("You cannot deactivate yourself."))
            services.deactivate(user)
            messages.success(request, _("%(name)s was deactivated.") % {"name": user.name})
        elif action == "reactivate":
            services.reactivate(user)
            messages.success(request, _("%(name)s was reactivated.") % {"name": user.name})
        elif action == "role":
            role = request.POST.get("role")
            if role not in Role.values:
                raise ValidationError(_("Unknown role."))
            services.change_role(user, role)
            messages.success(request, _("Role updated."))
        elif action == "reset_password":
            raw = services.reset_to_temp_password(user)
            request.session["_pmx_temp_pw"] = {"name": user.name, "email": user.email, "password": raw}
        else:
            raise ValidationError(_("Unknown action."))
        audit(request, f"user.{action}", user, {"role": request.POST.get("role")} if action == "role" else {})
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    return redirect("accounts:user_list")


@org_admin_required
@require_POST
def invite_revoke(request, pk):
    invite = get_object_or_404(UserInvite, pk=pk)
    invite.revoked_at = timezone.now()
    invite.save(update_fields=["revoked_at", "updated_at"])
    audit(request, "user.invite_revoked", invite)
    messages.success(request, _("Invitation revoked."))
    return redirect("accounts:user_list")
