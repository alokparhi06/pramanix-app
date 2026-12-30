"""S50 candidate sign-in (email OTP) and home (TST-01), account (SHR-04)."""
from __future__ import annotations

from collections import OrderedDict

from django import forms
from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_POST

from apps.core import ratelimit
from apps.core.i18n import all_language_choices

from . import services
from .decorators import candidate_required
from .models import IndexStatus

SESSION_KEY = "cand_login"


def _safe_next(request, nxt: str | None) -> str:
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure()):
        return nxt
    return reverse("candidate:home")


class EmailForm(forms.Form):
    email = forms.EmailField(label=_l("Email address"), max_length=254, widget=forms.EmailInput(attrs={
        "autocomplete": "email", "autofocus": True, "placeholder": "you@example.com", "inputmode": "email"}))


class AccountForm(forms.Form):
    name = forms.CharField(label=_l("Full name"), max_length=200, required=False,
                           widget=forms.TextInput(attrs={"autocomplete": "name"}))
    phone = forms.CharField(label=_l("Phone"), max_length=40, required=False,
                            widget=forms.TextInput(attrs={"autocomplete": "tel", "inputmode": "tel"}))
    preferred_language = forms.ChoiceField(label=_l("Preferred language"), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["preferred_language"].choices = [("", _("Same as my browser"))] + all_language_choices()

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if phone and not all(ch.isdigit() or ch in "+-() ." for ch in phone):
            raise forms.ValidationError(_("Use digits, spaces and + - ( ) only."))
        return phone


# --------------------------------------------------------------------------- sign in
def login_view(request):
    if request.candidate is not None:
        return redirect(_safe_next(request, request.GET.get("next")))
    nxt = request.GET.get("next") or request.POST.get("next") or ""
    error = ""
    if request.method == "POST":
        form = EmailForm(request.POST)
        if form.is_valid():
            ip = ratelimit.client_ip(request)
            if ratelimit.hit(f"cotp-send-ip:{ip}", services.OTP_SEND_PER_IP_10MIN, 600):
                error = _("Too many requests from this network. Please wait a few minutes and try again.")
            else:
                email = services.normalise_email(form.cleaned_data["email"])
                services.request_otp(email, ip, language=request.LANGUAGE_CODE)
                request.session[SESSION_KEY] = {"email": email, "next": nxt}
                return redirect("candidate:verify")
    else:
        form = EmailForm(initial={"email": request.GET.get("email", "")})
    return render(request, "candidate/login.html", {"form": form, "next": nxt, "error": error})


def verify_view(request):
    state = request.session.get(SESSION_KEY) or {}
    email = state.get("email")
    if not email:
        return redirect("candidate:login")
    error = ""
    if request.method == "POST":
        ip = ratelimit.client_ip(request)
        code = request.POST.get("code") or "".join(request.POST.get(f"d{i}", "") for i in range(1, 7))
        if ratelimit.hit(f"cotp-verify-ip:{ip}", services.OTP_VERIFY_PER_IP_10MIN, 600):
            error = _("Too many attempts from this network. Please wait a few minutes and try again.")
        else:
            res = services.verify_otp(email, code)
            if res.ok:
                request.session.pop(SESSION_KEY, None)
                _sess, raw = services.start_session(res.candidate, request)
                resp = HttpResponseRedirect(_safe_next(request, state.get("next")))
                services.set_session_cookie(resp, raw)
                if res.candidate.preferred_language:
                    resp.set_cookie(settings.LANGUAGE_COOKIE_NAME, res.candidate.preferred_language,
                                    max_age=365 * 86400, samesite="Lax")
                return resp
            if res.error == "locked":
                error = _("Too many wrong codes. For your security, sign-in is locked for %(m)s minutes.") % {
                    "m": settings.CANDIDATE_OTP_LOCK_MINUTES}
            elif res.error == "expired":
                error = _("This code has expired. Request a new one.")
            else:
                error = _("That code is not correct. Check the latest email and try again.")
    return render(request, "candidate/verify.html", {
        "email": email, "error": error, "minutes": settings.CANDIDATE_OTP_MINUTES, "digits": range(1, 7)})


@require_POST
def resend_view(request):
    state = request.session.get(SESSION_KEY) or {}
    email = state.get("email")
    if not email:
        return redirect("candidate:login")
    ip = ratelimit.client_ip(request)
    if not ratelimit.hit(f"cotp-send-ip:{ip}", services.OTP_SEND_PER_IP_10MIN, 600):
        services.request_otp(email, ip, language=request.LANGUAGE_CODE)
    messages.success(request, _("If this email has an invitation, a new code is on its way."))
    return redirect("candidate:verify")


@require_POST
def logout_view(request):
    services.revoke_session(getattr(request, "candidate_session", None))
    resp = redirect("candidate:login")
    services.clear_session_cookie(resp)
    return resp


# --------------------------------------------------------------------------- home (TST-01)
STATUS_ORDER = {IndexStatus.IN_PROGRESS: 0, IndexStatus.PENDING: 1, IndexStatus.SUBMITTED: 2,
                IndexStatus.EXPIRED: 3, IndexStatus.SUPERSEDED: 4}


@candidate_required
def home(request):
    now = timezone.now()
    rows = list(services.invitations_for(request.candidate).order_by("org_name", "-created_at"))
    groups: OrderedDict[str, dict] = OrderedDict()
    for r in rows:
        if r.status == IndexStatus.PENDING and r.expires_at <= now:
            r.status = IndexStatus.EXPIRED  # display only; the client schema's expiry job updates the row
        r.can_start = r.status in (IndexStatus.PENDING, IndexStatus.IN_PROGRESS) and (
            r.status == IndexStatus.IN_PROGRESS or r.expires_at > now)
        r.can_report = r.status == IndexStatus.SUBMITTED and r.report_allowed and r.report_mode != "off"
        g = groups.setdefault(str(r.client_id), {"org_name": r.org_name, "client": r.client, "items": []})
        g["items"].append(r)
    for g in groups.values():
        g["items"].sort(key=lambda r: (STATUS_ORDER.get(r.status, 9), r.expires_at))
    counts = {
        "open": sum(1 for r in rows if r.can_start),
        "submitted": sum(1 for r in rows if r.status == IndexStatus.SUBMITTED),
    }
    return render(request, "candidate/home.html", {"groups": list(groups.values()), "counts": counts,
                                                   "now": now})


@candidate_required
def open_invitation(request, client_id, invitation_id):
    """Home CTA -> the runner landing link (token is kept encrypted in the client schema for HR copy-link)."""
    from django_tenants.utils import tenant_context

    from apps.core.security import decrypt

    row = services.invitations_for(request.candidate).filter(client_id=client_id,
                                                             invitation_id=invitation_id).first()
    if row is None:
        raise Http404
    from apps.assessments.models import Invitation

    with tenant_context(row.client):
        inv = Invitation.objects.filter(pk=invitation_id, candidate_id=request.candidate.pk).first()
        token = decrypt(inv.token_enc) if inv and inv.token_enc else ""
    if not token:
        messages.error(request, _("Please use the link in your invitation email to open this assessment."))
        return redirect("candidate:home")
    return redirect("runner:landing", slug=row.client.slug, token=token)


# --------------------------------------------------------------------------- account (SHR-04)
@candidate_required
def account(request):
    cand = request.candidate
    if request.method == "POST":
        form = AccountForm(request.POST)
        if form.is_valid():
            d = form.cleaned_data
            cand.name, cand.phone, cand.preferred_language = d["name"].strip(), d["phone"], d["preferred_language"]
            cand.save(update_fields=["name", "phone", "preferred_language", "updated_at"])
            messages.success(request, _("Your details were saved."))
            resp = redirect("candidate:account")
            if cand.preferred_language:
                resp.set_cookie(settings.LANGUAGE_COOKIE_NAME, cand.preferred_language, max_age=365 * 86400,
                                samesite="Lax")
            return resp
    else:
        form = AccountForm(initial={"name": cand.name, "phone": cand.phone,
                                    "preferred_language": cand.preferred_language})
    return render(request, "candidate/account.html", {
        "form": form, "share_count": cand.shares.filter(enabled=True, revoked_at__isnull=True).count()})


@candidate_required
@require_POST
def account_delete(request):
    cand = request.candidate
    if (request.POST.get("confirm_email") or "").strip().lower() != cand.email.lower():
        messages.error(request, _("Type your email address exactly to confirm deletion."))
        return redirect("candidate:account")
    services.request_deletion(cand)
    request.candidate = None
    resp = render(request, "candidate/deleted.html", {"email": cand.email})
    services.clear_session_cookie(resp)
    return resp
