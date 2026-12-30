"""Pramanix tenant application (pramanix-app) settings.

One settings module driven by environment variables (.env in development).
See docs/ARCHITECTURE.md for the meaning of each block.
"""
from __future__ import annotations

import os
from pathlib import Path

from django.conf import global_settings
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    return str(os.environ.get(name, str(default))).lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-insecure-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ".localhost,127.0.0.1,localhost")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

# --------------------------------------------------------------------------- install identity
# Base domain under which tenants live: <slug>.<PRAMANIX_BASE_DOMAIN>
PRAMANIX_BASE_DOMAIN = env("PRAMANIX_BASE_DOMAIN", "localhost")
PRAMANIX_CANDIDATE_HOST = env("PRAMANIX_CANDIDATE_HOST", "localhost")  # app.pramanix.ai in prod
PRAMANIX_VERIFY_HOST = env("PRAMANIX_VERIFY_HOST", "localhost")  # verify.pramanix.ai in prod
PRAMANIX_SCHEME = env("PRAMANIX_SCHEME", "http")
PRAMANIX_PORT = env("PRAMANIX_PORT", "8000")  # appended to links in development only
PRAMANIX_INSTALL_ID = env("PRAMANIX_INSTALL_ID", "local-dev")
APP_VERSION = "0.1.0"

# --------------------------------------------------------------------------- apps (django-tenants)
SHARED_APPS = [
    "django_tenants",
    "apps.core",
    "apps.tenancy",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.postgres",
    "rest_framework",
    "django_htmx",
    "channels",
    "apps.candidates_global",
    "apps.sharing",
    "apps.catalog",
    "apps.control_link",
]

TENANT_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "apps.accounts",
    "apps.org",
    "apps.hiring",
    "apps.assessments",
    "apps.testing",
    "apps.ai",
    "apps.audit",
]

INSTALLED_APPS = list(SHARED_APPS) + [a for a in TENANT_APPS if a not in SHARED_APPS]

TENANT_MODEL = "tenancy.Client"
TENANT_DOMAIN_MODEL = "tenancy.Domain"
PUBLIC_SCHEMA_NAME = "public"
PUBLIC_SCHEMA_URLCONF = "pramanix.urls_public"
ROOT_URLCONF = "pramanix.urls_tenant"
SHOW_PUBLIC_IF_NO_TENANT_FOUND = False
TENANT_LIMIT_SET_CALLS = True

MIDDLEWARE = [
    "django_tenants.middleware.main.TenantMainMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "apps.tenancy.middleware.TenantStatusMiddleware",
    "apps.tenancy.middleware.SupportReadOnlyMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.StaffSessionGuardMiddleware",
    "apps.candidates_global.middleware.CandidateAuthMiddleware",
    "apps.core.i18n.PramanixLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.pramanix",
            ],
            "builtins": ["django.templatetags.i18n", "apps.core.templatetags.ui"],
        },
    }
]

WSGI_APPLICATION = "pramanix.wsgi.application"
ASGI_APPLICATION = "pramanix.asgi.application"

# --------------------------------------------------------------------------- database
DATABASES = {
    "default": {
        "ENGINE": "django_tenants.postgresql_backend",
        "NAME": env("DB_NAME", "pmx_tenants"),
        "USER": env("DB_USER", "pmx_app"),
        "PASSWORD": env("DB_PASSWORD", ""),
        "HOST": env("DB_HOST", "localhost"),
        "PORT": env("DB_PORT", "5432"),
        "CONN_MAX_AGE": int(env("DB_CONN_MAX_AGE", "60")),
        "TEST": {"NAME": env("DB_TEST_NAME", "test_pmx_tenants")},
    }
}
DATABASE_ROUTERS = ("django_tenants.routers.TenantSyncRouter",)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------- auth
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.StaffAuthBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dashboard"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "apps.accounts.passwords.PramanixPasswordValidator"},
]

# ACC-05 / ACC-06 / ACC-07 rules (PRD v3)
STAFF_MAX_FAILED_LOGINS = 5
STAFF_LOCKOUT_MINUTES = 15
STAFF_SESSION_HOURS = 8
STAFF_IDLE_MINUTES = int(env("STAFF_IDLE_MINUTES", "60"))
STAFF_TEMP_PASSWORD_HOURS = 24
STAFF_RESET_LINK_MINUTES = 30
CANDIDATE_OTP_MINUTES = 10
CANDIDATE_OTP_MAX_ATTEMPTS = 5
CANDIDATE_OTP_LOCK_MINUTES = 15
CANDIDATE_SESSION_DAYS = 7
CANDIDATE_COOKIE_NAME = "pmx_cand"

SESSION_COOKIE_AGE = STAFF_SESSION_HOURS * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env_bool("COOKIE_SECURE", False)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
MESSAGE_STORAGE = "django.contrib.messages.storage.cookie.CookieStorage"

# --------------------------------------------------------------------------- i18n (every language; org admin chooses)
LANGUAGE_CODE = "en"
LANGUAGES = global_settings.LANGUAGES
LANGUAGES_BIDI = global_settings.LANGUAGES_BIDI
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True
TIME_ZONE = "UTC"
USE_TZ = True
LANGUAGE_COOKIE_NAME = "pmx_lang"

# --------------------------------------------------------------------------- static and media
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}
# Object storage: "local" (MEDIA_ROOT/<bucket>/...) or "s3" (MinIO / S3, one bucket per client)
STORAGE_BACKEND = env("STORAGE_BACKEND", "local")
S3_ENDPOINT_URL = env("S3_ENDPOINT_URL", "http://localhost:9000")
S3_ACCESS_KEY = env("S3_ACCESS_KEY", "")
S3_SECRET_KEY = env("S3_SECRET_KEY", "")
S3_REGION = env("S3_REGION", "us-east-1")
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

# --------------------------------------------------------------------------- secrets
# 32-byte base64 key for AES-GCM encryption of AI keys, Judge0 token, invitation tokens, reference solutions
PRAMANIX_MASTER_KEY = env("PRAMANIX_MASTER_KEY", "")

# --------------------------------------------------------------------------- email
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Pramanix <no-reply@pramanix.ai>")

# --------------------------------------------------------------------------- AI (provider layer)
# AI_PROVIDER: fake | azure_openai | openai_compatible | anthropic | gemini | ollama
AI_PROVIDER = env("AI_PROVIDER", "fake")
AI_BASE_URL = env("AI_BASE_URL", "")
AI_API_KEY = env("AI_API_KEY", "")
AI_API_VERSION = env("AI_API_VERSION", "2024-10-21")
AI_MODEL_SMALL = env("AI_MODEL_SMALL", "gpt-4o-mini")
AI_MODEL_LARGE = env("AI_MODEL_LARGE", "gpt-4o")
AI_MODEL_EMBEDDING = env("AI_MODEL_EMBEDDING", "text-embedding-3-small")
AI_TIMEOUT_SECONDS = int(env("AI_TIMEOUT_SECONDS", "60"))

# --------------------------------------------------------------------------- Judge0
# JUDGE0_MODE: fake | judge0
JUDGE0_MODE = env("JUDGE0_MODE", "fake")
JUDGE0_URL = env("JUDGE0_URL", "http://localhost:2358")
JUDGE0_TOKEN = env("JUDGE0_TOKEN", "")
JUDGE0_RAPIDAPI_HOST = env("JUDGE0_RAPIDAPI_HOST", "")  # set when using Sulu / RapidAPI
JUDGE0_LANGUAGES = {"python": 71, "javascript": 63, "java": 62, "csharp": 51}

# --------------------------------------------------------------------------- Product Admin link (internal API)
CONTROL_API_URL = env("CONTROL_API_URL", "")  # e.g. https://admin.pramanix.ai
INTERNAL_API_KEY = env("INTERNAL_API_KEY", "dev-internal-key")  # HMAC key shared with pramanix-admin
INTERNAL_API_ALLOWED_IPS = env_list("INTERNAL_API_ALLOWED_IPS", "127.0.0.1,::1")
INTERNAL_API_MAX_SKEW_SECONDS = 300

# --------------------------------------------------------------------------- Celery / Channels / cache
REDIS_URL = env("REDIS_URL", "")
CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_RESULT_BACKEND = None
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", not bool(REDIS_URL))
CELERY_TASK_EAGER_PROPAGATES = False
CELERY_TIMEZONE = "UTC"
CHANNEL_LAYERS = (
    {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
    if REDIS_URL
    else {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
CACHES = (
    {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
    if REDIS_URL
    else {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
)

# --------------------------------------------------------------------------- DRF (only for runner JSON + internal API)
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "UNAUTHENTICATED_USER": None,
}

# --------------------------------------------------------------------------- security
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
