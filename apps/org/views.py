"""Organisation settings (S10 general/branding, language, defaults, anti-cheating, S15 proctoring, visibility,
retention, S12 AI provider, S13 usage) and the logo endpoint. Org Admin only except the logo."""
from __future__ import annotations

import hashlib
from copy import copy

from django.conf import settings as dj_settings
from django.contrib import messages
from django.db import connection, transaction
from django.http import Http404, HttpResponse, HttpResponseNotModified
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.permissions import org_admin_required
from apps.audit.services import audit
from apps.core.i18n import all_language_choices, language_name
from apps.core.security import decrypt, encrypt
from apps.core.storage import TenantStorage

from . import i18n_tools, services
from .forms import (
    AiProviderForm,
    DefaultsForm,
    EmailDeliveryForm,
    GeneralForm,
    IntegrityForm,
    LanguageForm,
    ProctoringForm,
    RetentionForm,
    VisibilityForm,
)
from .models import DEFAULT_INTEGRITY_WEIGHTS, LlmConfig, OrgSettings, ReportMode, SmtpConfig

SECTIONS = [
    ("general", gettext_lazy("General & branding"), "palette"),
    ("language", gettext_lazy("Language"), "languages"),
    ("defaults", gettext_lazy("Assessment defaults"), "clipboard-check"),
    ("integrity", gettext_lazy("Anti-cheating"), "shield"),
    ("proctoring", gettext_lazy("Proctoring"), "camera"),
    ("visibility", gettext_lazy("Visibility & reports"), "eye"),
    ("retention", gettext_lazy("Data retention"), "database"),
    ("ai", gettext_lazy("AI provider"), "cpu"),
    ("email", gettext_lazy("Email delivery"), "mail"),
    ("usage", gettext_lazy("Usage"), "activity"),
]
SECTION_KEYS = {s[0] for s in SECTIONS}


def _url(section: str) -> str:
    return reverse("org:settings") if section == "general" else reverse("org:section", args=[section])


def _render(request, section: str, ctx: dict):
    base = {"sections": SECTIONS, "section": section, "section_title": dict((k, t) for k, t, _i in SECTIONS)[section]}
    return render(request, f"org/settings/{section}.html", {**base, **ctx})


def _saved(request, org: OrgSettings, changed: dict, section: str):
    if changed:
        org.save()
        audit(request, "org.settings_updated", org, {"section": section, "changed": changed})
        messages.success(request, _("Settings saved."))
    else:
        messages.info(request, _("Nothing changed."))
    return redirect(_url(section))


def _diff(before: OrgSettings, after: OrgSettings, fields) -> dict:
    return {f: {"from": getattr(before, f), "to": getattr(after, f)} for f in fields
            if getattr(before, f) != getattr(after, f)}


@org_admin_required
def settings_view(request, section: str = "general"):
    if section not in SECTION_KEYS:
        raise Http404
    handler = globals()[f"_section_{section}"]
    return handler(request)


# --------------------------------------------------------------------------------------------- sections
def _section_general(request):
    org = OrgSettings.get_solo()
    before = copy(org)
    form = GeneralForm(request.POST or None, request.FILES or None, instance=org)
    if request.method == "POST" and form.is_valid():
        org = form.save(commit=False)
        changed = _diff(before, org, ["display_name", "brand_color", "report_footer", "hr_contact_email"])
        if form.cleaned_data.get("logo"):
            services.save_logo(org, form.logo_data, form.logo_ext)
            changed["logo"] = {"to": org.logo_path}
        elif form.cleaned_data.get("remove_logo") and org.logo_path:
            services.remove_logo(org)
            changed["logo"] = {"to": ""}
        return _saved(request, org, changed, "general")
    return _render(request, "general", {"form": form, "org": OrgSettings.get_solo()})


def _section_language(request):
    org = OrgSettings.get_solo()
    before = copy(org)
    before.enabled_languages = list(org.enabled_languages or [])
    form = LanguageForm(request.POST or None, instance=org)
    if request.method == "POST" and form.is_valid():
        org = form.save(commit=False)
        org.enabled_languages = form.cleaned_data["enabled_languages"]
        changed = _diff(before, org, ["default_language", "enabled_languages", "timezone"])
        return _saved(request, org, changed, "language")
    enabled = list(org.enabled_languages or [])
    if org.default_language not in enabled:
        enabled.insert(0, org.default_language)
    status = i18n_tools.translation_status(enabled)
    return _render(request, "language", {
        "form": form, "org": org, "status": status, "languages": all_language_choices(),
        "selected": set(form["enabled_languages"].value() or enabled),
        "missing": [s for s in status if not s["source"] and s["percent"] < 100],
    })


def _section_defaults(request):
    org = OrgSettings.get_solo()
    before = copy(org)
    form = DefaultsForm(request.POST or None, instance=org)
    if request.method == "POST" and form.is_valid():
        org = form.save(commit=False)
        return _saved(request, org, _diff(before, org, form.Meta.fields), "defaults")
    return _render(request, "defaults", {"form": form})


def _section_integrity(request):
    org = OrgSettings.get_solo()
    if request.method == "POST" and request.POST.get("action") == "reset_weights":
        old = dict(org.integrity_weights or {})
        org.integrity_weights = dict(DEFAULT_INTEGRITY_WEIGHTS)
        changed = {"integrity_weights": {"from": old, "to": org.integrity_weights}} if old != org.integrity_weights else {}
        return _saved(request, org, changed, "integrity")
    form = IntegrityForm(request.POST or None, org=org)
    if request.method == "POST" and form.is_valid():
        changed = {}
        weights = form.weights()
        if weights != {**DEFAULT_INTEGRITY_WEIGHTS, **(org.integrity_weights or {})}:
            changed["integrity_weights"] = {"from": org.integrity_weights, "to": weights}
        org.integrity_weights = weights
        mfe = form.cleaned_data["max_focus_events"]
        if mfe != org.max_focus_events:
            changed["max_focus_events"] = {"from": org.max_focus_events, "to": mfe}
        org.max_focus_events = mfe
        org.proctoring_defaults = {**(org.proctoring_defaults or {}), "max_focus_events": mfe}
        return _saved(request, org, changed, "integrity")
    return _render(request, "integrity", {"form": form})


def _section_proctoring(request):
    org = OrgSettings.get_solo()
    form = ProctoringForm(request.POST or None, org=org)
    if request.method == "POST" and form.is_valid():
        new = form.profile(org.proctoring_defaults)
        new["max_focus_events"] = org.max_focus_events
        old = dict(org.proctoring_defaults or {})
        changed = {k: {"from": old.get(k), "to": v} for k, v in new.items() if old.get(k) != v}
        org.proctoring_defaults = new
        days = form.cleaned_data["proctoring_retention_days"]
        if days != org.proctoring_retention_days:
            changed["proctoring_retention_days"] = {"from": org.proctoring_retention_days, "to": days}
        org.proctoring_retention_days = days
        return _saved(request, org, changed, "proctoring")
    return _render(request, "proctoring", {"form": form, "org": org})


def _section_visibility(request):
    org = OrgSettings.get_solo()
    before = copy(org)
    form = VisibilityForm(request.POST or None, instance=org)
    share_count = 0
    try:
        from apps.sharing.models import ReportShare

        share_count = ReportShare.objects.filter(client_id=connection.tenant.pk, enabled=True).count()
    except Exception:  # noqa: BLE001
        pass
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            org = form.save(commit=False)
            changed = _diff(before, org, ["hr_sees_all_candidates", "report_mode"])
            if "report_mode" in changed:
                if org.report_mode == ReportMode.OFF:
                    result = services.disable_report_sharing()
                    changed["report_mode"]["effect"] = result
                    if result["shares_disabled"]:
                        messages.warning(request, _("%(n)d share links were disabled.") % {"n": result["shares_disabled"]})
                else:
                    services.sync_report_mode(org.report_mode)
            return _saved(request, org, changed, "visibility")
    return _render(request, "visibility", {"form": form, "share_count": share_count, "org": org})


def _section_retention(request):
    org = OrgSettings.get_solo()
    before = copy(org)
    form = RetentionForm(request.POST or None, instance=org)
    if request.method == "POST" and form.is_valid():
        org = form.save(commit=False)
        return _saved(request, org, _diff(before, org, ["retention_days"]), "retention")
    return _render(request, "retention", {"form": form, "due": services.retention_due_count(org.retention_days),
                                          "days": org.retention_days})


def _section_ai(request):
    cfg = LlmConfig.get_solo()
    before = copy(cfg)
    form = AiProviderForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        cfg = form.save(commit=False)
        fields = ["mode", "provider", "base_url", "api_version", "model_small", "model_large", "model_embedding",
                  "fallback_to_platform"]
        changed = {f: {"from": getattr(before, f), "to": getattr(cfg, f)} for f in fields
                   if getattr(before, f) != getattr(cfg, f)}
        if form.cleaned_data.get("api_key"):
            cfg.api_key_enc = encrypt(form.cleaned_data["api_key"])
            changed["api_key"] = "replaced"
        elif form.cleaned_data.get("clear_key") and cfg.api_key_enc:
            cfg.api_key_enc = ""
            changed["api_key"] = "removed"
        cfg.save()  # saving also records that the admin made a choice (getting-started checklist)
        audit(request, "org.settings_updated", cfg, {"section": "ai", "changed": changed})
        messages.success(request, _("AI provider saved."))
        return redirect(_url("ai"))
    return _render(request, "ai", {"form": form, "cfg": cfg, "key_saved": bool(cfg.api_key_enc),
                                   "platform": {"provider": dj_settings.AI_PROVIDER,
                                                "small": dj_settings.AI_MODEL_SMALL,
                                                "large": dj_settings.AI_MODEL_LARGE,
                                                "embedding": dj_settings.AI_MODEL_EMBEDDING}})


EMAIL_FIELDS = ["mode", "host", "port", "security", "username", "from_email", "from_name", "reply_to",
                "fallback_to_platform"]


def _section_email(request):
    cfg = SmtpConfig.get_solo()
    before = copy(cfg)
    form = EmailDeliveryForm(request.POST or None, instance=cfg)
    if request.method == "POST" and form.is_valid():
        cfg = form.save(commit=False)
        changed = {f: {"from": getattr(before, f), "to": getattr(cfg, f)} for f in EMAIL_FIELDS
                   if getattr(before, f) != getattr(cfg, f)}
        if form.cleaned_data.get("password"):
            cfg.password_enc = encrypt(form.cleaned_data["password"])
            changed["password"] = "replaced"
        elif form.cleaned_data.get("clear_password") and cfg.password_enc:
            cfg.password_enc = ""
            changed["password"] = "removed"
        cfg.save()
        audit(request, "org.settings_updated", cfg, {"section": "email", "changed": changed})
        messages.success(request, _("Email delivery saved."))
        return redirect(_url("email"))
    return _render(request, "email", {
        "form": form, "cfg": cfg, "password_saved": bool(cfg.password_enc),
        "platform_from": dj_settings.DEFAULT_FROM_EMAIL,
        "platform_live": "smtp" in dj_settings.EMAIL_BACKEND and bool(dj_settings.EMAIL_HOST),
        "test_to": request.user.email})


def _section_usage(request):
    usage = services.usage_this_month()
    return _render(request, "usage", {"usage": usage, "limits": services.plan_limits(usage),
                                      "plan": getattr(connection.tenant, "plan_code", "")})


# --------------------------------------------------------------------------------------------- HTMX helpers
@org_admin_required
@require_POST
def ai_test(request):
    """Test the provider configuration currently in the form (key: posted one, else the saved one)."""
    saved = LlmConfig.get_solo()
    form = AiProviderForm(request.POST, instance=copy(saved))
    form.is_valid()  # populate cleaned_data; errors are reported by the test itself
    cfg = copy(saved)
    for f in ("provider", "base_url", "api_version", "model_small", "model_large", "model_embedding"):
        if f in request.POST:
            setattr(cfg, f, (request.POST.get(f) or "").strip())
    cfg.mode = request.POST.get("mode") or saved.mode
    key = (request.POST.get("api_key") or "").strip() or None
    if key is None and saved.api_key_enc:
        try:
            key = decrypt(saved.api_key_enc)
        except Exception:  # noqa: BLE001
            key = None
    try:
        from apps.ai.provider import test_connection

        ok, message = test_connection(cfg, key)
    except ImportError:
        ok, message = False, _("The AI module is not available on this installation yet.")
    except Exception as exc:  # noqa: BLE001 - surface provider errors to the admin, never the key
        ok, message = False, str(exc)[:300]
    if key:
        message = (message or "").replace(key, "••••")
    LlmConfig.objects.filter(pk=1).update(last_tested_at=timezone.now(), last_test_ok=ok,
                                          last_test_message=(message or "")[:500])
    audit(request, "org.ai_tested", saved, {"provider": cfg.provider or "platform", "ok": ok})
    return render(request, "org/settings/_ai_test_result.html", {"ok": ok, "message": message})


@org_admin_required
@require_POST
def email_test(request):
    """Send a test email with the SMTP settings in the form (password: posted one, else the saved one)."""
    from apps.core.emails import send_test_email

    saved = SmtpConfig.get_solo()
    form = EmailDeliveryForm(request.POST, instance=copy(saved))
    form.is_valid()
    cfg = copy(saved)
    for f in ("host", "port", "security", "username", "from_email", "from_name", "reply_to"):
        if f in form.cleaned_data:
            setattr(cfg, f, form.cleaned_data[f])
    password = (request.POST.get("password") or "").strip() or None
    if password is None and saved.password_enc:
        try:
            password = decrypt(saved.password_enc)
        except Exception:  # noqa: BLE001
            password = None
    to = (request.POST.get("test_to") or "").strip() or request.user.email
    bad = [str(e) for f in ("host", "port") for e in form.errors.get(f, [])]
    if bad:
        ok, message = False, " ".join(bad)
    else:
        ok, message = send_test_email(cfg, password, to)
    SmtpConfig.objects.filter(pk=1).update(last_tested_at=timezone.now(), last_test_ok=ok,
                                           last_test_message=(message or "")[:500])
    audit(request, "org.email_tested", saved, {"host": cfg.host, "to": to, "ok": ok})
    return render(request, "org/settings/_email_test_result.html", {"ok": ok, "message": message})


@org_admin_required
@require_GET
def retention_preview(request):
    try:
        days = max(30, min(730, int(request.GET.get("retention_days", ""))))
    except ValueError:
        days = OrgSettings.get_solo().retention_days
    return render(request, "org/settings/_retention_due.html",
                  {"due": services.retention_due_count(days), "days": days})


@org_admin_required
@require_POST
def translate_language(request):
    code = request.POST.get("language", "")
    org = OrgSettings.get_solo()
    enabled = set(org.enabled_languages or []) | {org.default_language}
    if code not in enabled or code == dj_settings.LANGUAGE_CODE:
        messages.error(request, _("Choose one of your enabled languages."))
        return redirect(_url("language"))
    from .tasks import translate_language_task

    schema = connection.schema_name
    audit(request, "org.translations_requested", detail={"language": code})
    transaction.on_commit(lambda: translate_language_task.delay(schema, code))
    messages.success(request, _("Translating missing text into %(lang)s. Refresh in a minute to see progress.")
                     % {"lang": language_name(code)})
    return redirect(_url("language"))


# --------------------------------------------------------------------------------------------- logo
@require_GET
def logo(request):
    """Serve the organisation logo (staff sidebar, candidate pages, emails). Public: logos are not secret."""
    tenant = getattr(connection, "tenant", None)
    if tenant is None or tenant.schema_name == "public":
        raise Http404
    org = OrgSettings.get_cached()
    if not org.logo_path:
        raise Http404
    digest = hashlib.sha256(f"{org.logo_path}:{org.updated_at.isoformat()}".encode()).hexdigest()[:32]
    etag = f'"{digest}"'
    if request.headers.get("If-None-Match") == etag:
        resp = HttpResponseNotModified()
        resp["ETag"] = etag
        return resp
    storage = TenantStorage()
    if not storage.exists(org.logo_path):
        raise Http404
    is_svg = org.logo_path.endswith(".svg")
    resp = HttpResponse(storage.read(org.logo_path), content_type="image/svg+xml" if is_svg else "image/png")
    resp["ETag"] = etag
    resp["Cache-Control"] = "public, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    if is_svg:
        resp["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return resp
