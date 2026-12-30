"""Client schema: organisation settings and AI provider (singleton rows, id = 1). PRD ORG-01..07, LLM-01..04."""
from __future__ import annotations

from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import connection, models
from django.db.models import Q

from apps.core.models import TimestampedModel, choice_check

DEFAULT_INTEGRITY_WEIGHTS = {
    "fullscreen_exit": 8, "tab_switch": 8, "window_blur": 8,
    "paste_attempt": 3, "copy_attempt": 3, "right_click": 3, "shortcut_blocked": 3,
    "large_insert": 5, "second_monitor": 15, "session_replaced": 25, "ip_change": 15,
    "fast_answer": 5, "no_face": 10, "multiple_faces": 20, "looking_away": 5,
    "voice_detected": 5, "camera_stopped": 15, "screen_share_stopped": 15, "snapshot": 0,
}

DEFAULT_PROCTORING = {
    "layer1_enabled": True, "max_focus_events": 3, "block_copy_paste": True, "detect_second_monitor": True,
    "layer2_enabled": False, "snapshot_interval_sec": 45, "face_detection": True, "mic_check": False,
    "layer3_enabled": False,
    "layer4_enabled": True, "shuffle": True, "per_question_timer": False, "no_back_navigation": False,
}


def _default_weights():
    return dict(DEFAULT_INTEGRITY_WEIGHTS)


def _default_proctoring():
    return dict(DEFAULT_PROCTORING)


def _default_languages():
    return ["en"]


class ReportMode(models.TextChoices):
    OFF = "off", "Off"
    BAND = "band", "Band only"
    SCORE_BAND = "score_band", "Score and band"


class OrgSettings(TimestampedModel):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    # branding (ORG-01)
    display_name = models.CharField(max_length=200, blank=True, default="")
    logo_path = models.CharField(max_length=300, blank=True, default="")
    brand_color = models.CharField(max_length=7, default="#5B5BF6")
    report_footer = models.CharField(max_length=500, blank=True, default="")
    hr_contact_email = models.EmailField(blank=True, default="")
    # language (all languages supported; org admin decides)
    default_language = models.CharField(max_length=15, default="en")
    enabled_languages = models.JSONField(default=_default_languages)
    timezone = models.CharField(max_length=60, default="Asia/Kolkata")
    # defaults (ORG-02)
    default_duration_min = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(10), MaxValueValidator(180)])
    default_pass_threshold = models.PositiveSmallIntegerField(
        default=60, validators=[MinValueValidator(30), MaxValueValidator(90)])
    bank_mix_pct = models.PositiveSmallIntegerField(default=50, validators=[MaxValueValidator(100)])
    negative_marking = models.BooleanField(default=False)
    default_link_validity_hours = models.PositiveSmallIntegerField(
        default=72, validators=[MinValueValidator(24), MaxValueValidator(336)])
    # anti-cheating (ORG-03) and proctoring (PRC-01, PRC-22)
    max_focus_events = models.PositiveSmallIntegerField(
        default=3, validators=[MinValueValidator(1), MaxValueValidator(10)])
    integrity_weights = models.JSONField(default=_default_weights)
    proctoring_defaults = models.JSONField(default=_default_proctoring)
    proctoring_retention_days = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(7), MaxValueValidator(180)])
    # visibility, report mode, retention (ORG-04..06)
    hr_sees_all_candidates = models.BooleanField(default=True)
    report_mode = models.CharField(max_length=20, choices=ReportMode.choices, default=ReportMode.BAND)
    retention_days = models.PositiveSmallIntegerField(
        default=180, validators=[MinValueValidator(30), MaxValueValidator(730)])

    class Meta:
        db_table = "org_settings"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="org_settings_singleton_chk"),
            choice_check("report_mode", ReportMode, "org_settings_report_mode_chk"),
            models.CheckConstraint(condition=Q(max_focus_events__gte=1, max_focus_events__lte=10),
                                   name="org_settings_focus_chk"),
            models.CheckConstraint(condition=Q(retention_days__gte=30, retention_days__lte=730),
                                   name="org_settings_retention_chk"),
            models.CheckConstraint(condition=Q(proctoring_retention_days__gte=7, proctoring_retention_days__lte=180),
                                   name="org_settings_media_retention_chk"),
        ]

    @classmethod
    def _cache_key(cls) -> str:
        return f"org_settings:{getattr(connection, 'schema_name', 'public')}"

    @classmethod
    def get_solo(cls) -> OrgSettings:
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    @classmethod
    def get_cached(cls) -> OrgSettings:
        key = cls._cache_key()
        obj = cache.get(key)
        if obj is None:
            obj = cls.get_solo()
            cache.set(key, obj, 60)
        return obj

    def save(self, *args, **kwargs):
        self.id = 1
        super().save(*args, **kwargs)
        cache.delete(self._cache_key())

    @property
    def org_name(self) -> str:
        tenant = getattr(connection, "tenant", None)
        return self.display_name or (tenant.name if tenant else "")


class Provider(models.TextChoices):
    AZURE_OPENAI = "azure_openai", "Azure OpenAI"
    OPENAI_COMPATIBLE = "openai_compatible", "OpenAI-compatible"
    ANTHROPIC = "anthropic", "Anthropic"
    GEMINI = "gemini", "Google Gemini"
    OLLAMA = "ollama", "Ollama (self-hosted)"


class LlmConfig(TimestampedModel):
    """mode=platform uses the install default (catalog/env); mode=custom uses the org's own provider (LLM-02)."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    mode = models.CharField(max_length=20, default="platform")
    provider = models.CharField(max_length=30, choices=Provider.choices, blank=True, default="")
    base_url = models.CharField(max_length=300, blank=True, default="")
    api_version = models.CharField(max_length=40, blank=True, default="")
    api_key_enc = models.TextField(blank=True, default="")
    model_small = models.CharField(max_length=100, blank=True, default="")
    model_large = models.CharField(max_length=100, blank=True, default="")
    model_embedding = models.CharField(max_length=100, blank=True, default="")
    fallback_to_platform = models.BooleanField(default=True)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_message = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "llm_config"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="llm_config_singleton_chk"),
            choice_check("mode", ["platform", "custom"], "llm_config_mode_chk"),
        ]

    @classmethod
    def get_solo(cls) -> LlmConfig:
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    def save(self, *args, **kwargs):
        self.id = 1
        super().save(*args, **kwargs)


class EmailMode(models.TextChoices):
    PLATFORM = "platform", "Platform default"
    CUSTOM = "custom", "Own SMTP server"
    OFF = "off", "Do not send emails"


class SmtpSecurity(models.TextChoices):
    STARTTLS = "starttls", "STARTTLS (port 587)"
    SSL = "ssl", "SSL/TLS (port 465)"
    NONE = "none", "None (not recommended)"


class SmtpConfig(TimestampedModel):
    """How this organisation's emails go out (invitations, staff invites, password resets, results).

    mode=platform -> the install's SMTP from .env; mode=custom -> the org's own SMTP server;
    mode=off -> nothing is sent (HR copies invitation links by hand).
    """

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    mode = models.CharField(max_length=20, choices=EmailMode.choices, default=EmailMode.PLATFORM)
    host = models.CharField(max_length=255, blank=True, default="")
    port = models.PositiveIntegerField(default=587, validators=[MinValueValidator(1), MaxValueValidator(65535)])
    security = models.CharField(max_length=10, choices=SmtpSecurity.choices, default=SmtpSecurity.STARTTLS)
    username = models.CharField(max_length=255, blank=True, default="")
    password_enc = models.TextField(blank=True, default="")
    from_email = models.EmailField(blank=True, default="")
    from_name = models.CharField(max_length=120, blank=True, default="")
    reply_to = models.EmailField(blank=True, default="")
    fallback_to_platform = models.BooleanField(default=False)
    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_message = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "smtp_config"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="smtp_config_singleton_chk"),
            choice_check("mode", EmailMode, "smtp_config_mode_chk"),
            choice_check("security", SmtpSecurity, "smtp_config_security_chk"),
        ]

    @classmethod
    def _cache_key(cls) -> str:
        return f"smtp_config:{getattr(connection, 'schema_name', 'public')}"

    @classmethod
    def get_solo(cls) -> SmtpConfig:
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    @classmethod
    def get_cached(cls) -> SmtpConfig:
        key = cls._cache_key()
        obj = cache.get(key)
        if obj is None:
            obj = cls.get_solo()
            cache.set(key, obj, 60)
        return obj

    def save(self, *args, **kwargs):
        self.id = 1
        super().save(*args, **kwargs)
        cache.delete(self._cache_key())
