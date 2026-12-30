"""Forms for organisation settings (S10, S12, S15). Ranges follow PRD 8.7 and the model validators."""
from __future__ import annotations

import re
import zoneinfo

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from apps.core.i18n import all_language_choices

from .models import (
    DEFAULT_INTEGRITY_WEIGHTS,
    DEFAULT_PROCTORING,
    LlmConfig,
    OrgSettings,
    Provider,
    ReportMode,
    SmtpConfig,
    SmtpSecurity,
)

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

EVENT_LABELS = {
    "fullscreen_exit": _("Left fullscreen"), "tab_switch": _("Tab switch"), "window_blur": _("Window lost focus"),
    "paste_attempt": _("Paste attempt"), "copy_attempt": _("Copy attempt"), "right_click": _("Right click"),
    "shortcut_blocked": _("Blocked shortcut"), "large_insert": _("Large insertion in code editor"),
    "second_monitor": _("Second monitor detected"), "session_replaced": _("Second device / session replaced"),
    "ip_change": _("IP address changed"), "fast_answer": _("Very fast answer"), "no_face": _("No face in camera"),
    "multiple_faces": _("Multiple faces"), "looking_away": _("Looking away"), "voice_detected": _("Voice detected"),
    "camera_stopped": _("Camera stopped"), "screen_share_stopped": _("Screen sharing stopped"),
    "snapshot": _("Routine snapshot"),
}
EVENT_LAYERS = {
    "fullscreen_exit": 1, "tab_switch": 1, "window_blur": 1, "paste_attempt": 1, "copy_attempt": 1, "right_click": 1,
    "shortcut_blocked": 1, "large_insert": 1, "second_monitor": 1, "session_replaced": 1, "ip_change": 1,
    "fast_answer": 4, "no_face": 2, "multiple_faces": 2, "looking_away": 2, "voice_detected": 2,
    "camera_stopped": 2, "screen_share_stopped": 3, "snapshot": 2,
}


def _num(**attrs):
    return forms.NumberInput(attrs=attrs)


class GeneralForm(forms.ModelForm):
    logo = forms.FileField(required=False, label=_("Logo"), help_text=_("PNG or SVG, up to 1 MB."),
                           widget=forms.ClearableFileInput(attrs={"accept": ".png,.svg,image/png,image/svg+xml"}))
    remove_logo = forms.BooleanField(required=False, label=_("Remove the current logo"))

    class Meta:
        model = OrgSettings
        fields = ["display_name", "brand_color", "report_footer", "hr_contact_email"]
        labels = {
            "display_name": _("Display name"), "brand_color": _("Brand colour"),
            "report_footer": _("Report footer"), "hr_contact_email": _("HR contact email"),
        }
        help_texts = {
            "display_name": _("Shown in the app, on reports and in emails. Leave empty to use the registered name."),
            "report_footer": _("Printed at the bottom of HR and candidate reports and emails."),
            "hr_contact_email": _("Candidates see this address when they need help."),
        }
        widgets = {
            "brand_color": forms.TextInput(attrs={"type": "color", "data-brand-picker": ""}),
            "report_footer": forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        }

    def clean_brand_color(self):
        value = (self.cleaned_data.get("brand_color") or "").strip()
        if not HEX_RE.match(value):
            raise ValidationError(_("Use a colour like #5B5BF6."))
        return value.upper()

    def clean_logo(self):
        upload = self.cleaned_data.get("logo")
        if not upload:
            return None
        from .services import validate_logo

        self.logo_data, self.logo_ext = validate_logo(upload)
        return upload


class LanguageForm(forms.ModelForm):
    default_language = forms.ChoiceField(label=_("Default language"), choices=())
    enabled_languages = forms.MultipleChoiceField(
        label=_("Enabled languages"), choices=(), widget=forms.CheckboxSelectMultiple,
        help_text=_("Staff and candidates can switch between these languages."))
    timezone = forms.ChoiceField(label=_("Time zone"), choices=())

    class Meta:
        model = OrgSettings
        fields = ["default_language", "enabled_languages", "timezone"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = all_language_choices()
        self.fields["default_language"].choices = choices
        self.fields["enabled_languages"].choices = choices
        self.fields["timezone"].choices = [(z, z) for z in sorted(zoneinfo.available_timezones())]

    def clean(self):
        data = super().clean()
        enabled = list(data.get("enabled_languages") or [])
        default = data.get("default_language")
        if not enabled:
            raise ValidationError(_("Enable at least one language."))
        if default and default not in enabled:
            enabled.insert(0, default)
        data["enabled_languages"] = enabled
        return data


class DefaultsForm(forms.ModelForm):
    class Meta:
        model = OrgSettings
        fields = ["default_duration_min", "default_pass_threshold", "bank_mix_pct", "negative_marking",
                  "default_link_validity_hours"]
        labels = {
            "default_duration_min": _("Duration (minutes)"), "default_pass_threshold": _("Pass threshold (%)"),
            "bank_mix_pct": _("Questions from the bank (%)"), "negative_marking": _("Negative marking"),
            "default_link_validity_hours": _("Link validity (hours)"),
        }
        help_texts = {
            "default_duration_min": _("10 to 180 minutes."), "default_pass_threshold": _("30% to 90%."),
            "bank_mix_pct": _("Share of approved bank questions reused before AI drafts new ones."),
            "negative_marking": _("Wrong answers deduct a quarter of the question's points."),
            "default_link_validity_hours": _("24 hours to 14 days (336 hours)."),
        }
        widgets = {
            "default_duration_min": _num(min=10, max=180), "default_pass_threshold": _num(min=30, max=90),
            "bank_mix_pct": forms.NumberInput(attrs={"type": "range", "min": 0, "max": 100, "step": 5,
                                                     "data-range-out": "bank-mix-out"}),
            "default_link_validity_hours": _num(min=24, max=336),
        }

    def clean_default_link_validity_hours(self):
        v = self.cleaned_data["default_link_validity_hours"]
        if v > 336:
            raise ValidationError(_("Link validity can be at most 14 days (336 hours)."))
        return v

    def clean_bank_mix_pct(self):
        v = self.cleaned_data["bank_mix_pct"]
        if v < 0 or v > 100:
            raise ValidationError(_("Choose a value from 0 to 100."))
        return v


class IntegrityForm(forms.Form):
    max_focus_events = forms.IntegerField(
        label=_("Focus events before auto-submit"), min_value=1, max_value=10, widget=_num(min=1, max=10),
        help_text=_("Tab switches or window blurs allowed before the test submits itself (1 to 10)."))

    def __init__(self, *args, org: OrgSettings, **kwargs):
        weights = {**DEFAULT_INTEGRITY_WEIGHTS, **(org.integrity_weights or {})}
        initial = {"max_focus_events": org.max_focus_events}
        initial.update({f"w_{k}": weights.get(k, 0) for k in DEFAULT_INTEGRITY_WEIGHTS})
        kwargs.setdefault("initial", initial)
        super().__init__(*args, **kwargs)
        for key in DEFAULT_INTEGRITY_WEIGHTS:
            self.fields[f"w_{key}"] = forms.IntegerField(
                label=EVENT_LABELS.get(key, key), min_value=0, max_value=50, widget=_num(min=0, max=50))

    def weight_rows(self):
        return [{"key": k, "field": self[f"w_{k}"], "layer": EVENT_LAYERS.get(k, 1),
                 "default": DEFAULT_INTEGRITY_WEIGHTS[k]} for k in DEFAULT_INTEGRITY_WEIGHTS]

    def weights(self) -> dict:
        return {k: self.cleaned_data[f"w_{k}"] for k in DEFAULT_INTEGRITY_WEIGHTS}


PROCTORING_LABELS = {
    "layer1_enabled": _("Layer 1 · Browser lock"), "block_copy_paste": _("Block copy, paste and right-click"),
    "detect_second_monitor": _("Detect a second monitor"),
    "layer2_enabled": _("Layer 2 · Webcam"), "snapshot_interval_sec": _("Snapshot every (seconds)"),
    "face_detection": _("In-browser face detection"), "mic_check": _("Microphone level check"),
    "layer3_enabled": _("Layer 3 · Screen share"),
    "layer4_enabled": _("Layer 4 · Test design"), "shuffle": _("Shuffle questions and options"),
    "per_question_timer": _("Per-question timer"), "no_back_navigation": _("No going back"),
}
PROCTORING_LAYERS = [
    (1, "layer1_enabled", ["block_copy_paste", "detect_second_monitor"], "lock",
     _("Fullscreen, focus tracking, blocked copy and paste, one active session.")),
    (2, "layer2_enabled", ["snapshot_interval_sec", "face_detection", "mic_check"], "camera",
     _("Reference photo and periodic snapshots; face and voice checks run in the browser.")),
    (3, "layer3_enabled", [], "monitor", _("The candidate shares the entire screen for the whole test.")),
    (4, "layer4_enabled", ["shuffle", "per_question_timer", "no_back_navigation"], "layers",
     _("Shuffling, per-question timers and no-back navigation.")),
]


class ProctoringForm(forms.Form):
    proctoring_retention_days = forms.IntegerField(
        label=_("Keep proctoring media for (days)"), min_value=7, max_value=180, widget=_num(min=7, max=180),
        help_text=_("Snapshots and reference photos are deleted after this many days (7 to 180)."))

    def __init__(self, *args, org: OrgSettings, **kwargs):
        prof = {**DEFAULT_PROCTORING, **(org.proctoring_defaults or {})}
        initial = {k: v for k, v in prof.items()}
        initial["proctoring_retention_days"] = org.proctoring_retention_days
        kwargs.setdefault("initial", initial)
        super().__init__(*args, **kwargs)
        for key, default in DEFAULT_PROCTORING.items():
            if key == "max_focus_events":
                continue  # edited on the anti-cheating tab
            if isinstance(default, bool):
                self.fields[key] = forms.BooleanField(required=False, label=PROCTORING_LABELS.get(key, key))
            else:
                self.fields[key] = forms.IntegerField(label=PROCTORING_LABELS.get(key, key), min_value=30,
                                                      max_value=60, widget=_num(min=30, max=60))

    def layers(self):
        return [{"n": n, "toggle": self[toggle], "settings": [self[s] for s in opts], "icon": icon, "desc": desc}
                for n, toggle, opts, icon, desc in PROCTORING_LAYERS]

    def profile(self, current: dict) -> dict:
        prof = {**DEFAULT_PROCTORING, **(current or {})}
        for key in DEFAULT_PROCTORING:
            if key in self.cleaned_data:
                prof[key] = self.cleaned_data[key]
        return prof


class VisibilityForm(forms.ModelForm):
    report_mode = forms.ChoiceField(
        label=_("Candidate report"), widget=forms.RadioSelect,
        choices=[(ReportMode.OFF, _("Off")), (ReportMode.BAND, _("Band only")),
                 (ReportMode.SCORE_BAND, _("Score and band"))])

    class Meta:
        model = OrgSettings
        fields = ["hr_sees_all_candidates", "report_mode"]
        labels = {"hr_sees_all_candidates": _("HR users see all candidates")}
        help_texts = {"hr_sees_all_candidates": _("When off, HR users see only candidates they added. "
                                                  "Org Admins always see everyone.")}


class RetentionForm(forms.ModelForm):
    class Meta:
        model = OrgSettings
        fields = ["retention_days"]
        labels = {"retention_days": _("Keep candidate data for (days)")}
        help_texts = {"retention_days": _("30 to 730 days after the candidate's last activity. "
                                          "Then names, contact details and resumes are removed; scores stay.")}
        widgets = {"retention_days": forms.NumberInput(attrs={"min": 30, "max": 730, "data-retention-input": ""})}


class AiProviderForm(forms.ModelForm):
    mode = forms.ChoiceField(label=_("Provider"), widget=forms.RadioSelect, choices=[
        ("platform", _("Platform default")), ("custom", _("Our own provider"))])
    provider = forms.ChoiceField(label=_("Service"), required=False,
                                 choices=[("", "—")] + [(p.value, p.label) for p in Provider])
    api_key = forms.CharField(label=_("API key"), required=False, strip=True,
                              widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}),
                              help_text=_("Stored encrypted. It is never shown again; leave empty to keep the saved key."))
    clear_key = forms.BooleanField(required=False, label=_("Remove the saved key"))

    class Meta:
        model = LlmConfig
        fields = ["mode", "provider", "base_url", "api_version", "model_small", "model_large", "model_embedding",
                  "fallback_to_platform"]
        labels = {
            "base_url": _("Base URL / endpoint"), "api_version": _("API version"),
            "model_small": _("Small model (extraction, matching)"), "model_large": _("Large model (question generation)"),
            "model_embedding": _("Embedding model"), "fallback_to_platform": _("Fall back to the platform default if our provider fails"),
        }
        widgets = {"base_url": forms.URLInput(attrs={"placeholder": "https://…"})}

    NEEDS_URL = {"azure_openai", "openai_compatible", "ollama"}
    NO_KEY = {"ollama"}

    def clean_base_url(self):
        url = (self.cleaned_data.get("base_url") or "").strip()
        if url and not url.lower().startswith(("https://", "http://")):
            raise ValidationError(_("Enter a full URL starting with https://"))
        return url

    def clean(self):
        data = super().clean()
        if data.get("mode") != "custom":
            return data
        provider = data.get("provider")
        if not provider:
            self.add_error("provider", _("Choose a service."))
            return data
        if provider in self.NEEDS_URL and not data.get("base_url"):
            self.add_error("base_url", _("This service needs a base URL."))
        if provider == "azure_openai" and not data.get("api_version"):
            self.add_error("api_version", _("Azure OpenAI needs an API version, for example 2024-10-21."))
        for f in ("model_small", "model_large"):
            if not data.get(f):
                self.add_error(f, _("Enter a model or deployment name."))
        has_key = bool(data.get("api_key")) or (bool(self.instance.api_key_enc) and not data.get("clear_key"))
        if provider not in self.NO_KEY and not has_key:
            self.add_error("api_key", _("Enter the API key."))
        return data


class EmailDeliveryForm(forms.ModelForm):
    mode = forms.ChoiceField(label=_("Send emails"), widget=forms.RadioSelect, choices=[
        ("platform", _("Platform default")), ("custom", _("Our own SMTP server")), ("off", _("Do not send emails"))])
    security = forms.ChoiceField(label=_("Encryption"), choices=[
        (SmtpSecurity.STARTTLS, _("STARTTLS (usually port 587)")), (SmtpSecurity.SSL, _("SSL/TLS (usually port 465)")),
        (SmtpSecurity.NONE, _("None (not recommended)"))])
    password = forms.CharField(label=_("Password / app password"), required=False, strip=True,
                               widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
                               help_text=_("Stored encrypted. It is never shown again; "
                                           "leave empty to keep the saved one."))
    clear_password = forms.BooleanField(required=False, label=_("Remove the saved password"))

    class Meta:
        model = SmtpConfig
        fields = ["mode", "host", "port", "security", "username", "from_email", "from_name", "reply_to",
                  "fallback_to_platform"]
        labels = {
            "host": _("SMTP host"), "port": _("Port"), "username": _("Username"),
            "from_email": _("From address"), "from_name": _("From name"), "reply_to": _("Reply-to address"),
            "fallback_to_platform": _("If our server fails, send through the platform instead"),
        }
        help_texts = {
            "host": _("For example smtp.gmail.com, smtp.office365.com or smtp.zoho.in."),
            "username": _("Usually the full mailbox address."),
            "from_email": _("Leave empty to use the username. Gmail only allows your own address or a verified alias."),
            "from_name": _("Leave empty to use the organisation name."),
            "reply_to": _("Optional. Candidate replies go here."),
        }
        widgets = {"host": forms.TextInput(attrs={"placeholder": "smtp.gmail.com"}),
                   "port": forms.NumberInput(attrs={"min": 1, "max": 65535})}

    def clean_host(self):
        host = (self.cleaned_data.get("host") or "").strip().lower()
        if host and ("://" in host or "/" in host or " " in host):
            raise ValidationError(_("Enter only the host name, for example smtp.gmail.com"))
        return host

    def clean(self):
        data = super().clean()
        if data.get("mode") != "custom":
            return data
        if not data.get("host"):
            self.add_error("host", _("Enter the SMTP host."))
        if data.get("username"):
            has_pw = bool(data.get("password")) or (bool(self.instance.password_enc) and not data.get("clear_password"))
            if not has_pw:
                self.add_error("password", _("Enter the password."))
        if not data.get("from_email") and "@" not in (data.get("username") or ""):
            self.add_error("from_email", _("Enter the address emails are sent from."))
        return data
