"""Language selection.

Every language Django knows is available (settings.LANGUAGES). The Org Admin chooses the default
language and which languages staff and candidates may pick (org_settings.default_language /
enabled_languages). Order of preference for a request:
  1. explicit choice stored on the staff user or candidate (or the pmx_lang cookie)
  2. organisation default
  3. browser Accept-Language, if enabled for the organisation
  4. English
"""
from __future__ import annotations

from django.conf import settings
from django.db import connection
from django.utils import translation
from django.utils.translation import trans_real

ALL_LANGUAGE_CODES = {code for code, _ in settings.LANGUAGES}


def language_name(code: str) -> str:
    try:
        info = translation.get_language_info(code)
    except KeyError:
        return code
    if info["name_local"] == info["name"]:
        return info["name"]
    return f"{info['name_local']} · {info['name']}"


def all_language_choices() -> list[tuple[str, str]]:
    return sorted(((c, language_name(c)) for c in ALL_LANGUAGE_CODES), key=lambda x: x[1].lower())


def org_language_policy() -> tuple[str, list[str]]:
    """(default_language, enabled_languages) for the current tenant schema; all languages on public."""
    tenant = getattr(connection, "tenant", None)
    if tenant is None or tenant.schema_name == "public":
        return settings.LANGUAGE_CODE, sorted(ALL_LANGUAGE_CODES)
    from apps.org.models import OrgSettings

    s = OrgSettings.get_cached()
    enabled = [c for c in (s.enabled_languages or []) if c in ALL_LANGUAGE_CODES] or [s.default_language]
    if s.default_language not in enabled:
        enabled.insert(0, s.default_language)
    return s.default_language, enabled


def pick_language(request) -> str:
    default, enabled = org_language_policy()
    candidates: list[str | None] = []
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        candidates.append(getattr(user, "preferred_language", None))
    cand = getattr(request, "candidate", None)
    if cand is not None:
        candidates.append(cand.preferred_language)
    candidates.append(request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME))
    for code in candidates:
        if code and code in enabled:
            return code
    tenant = getattr(connection, "tenant", None)
    if tenant is not None and tenant.schema_name != "public" and default in enabled:
        return default
    for accept_lang, _ in trans_real.parse_accept_lang_header(request.META.get("HTTP_ACCEPT_LANGUAGE", "")):
        code = accept_lang.split("-")[0].lower()
        if code in enabled:
            return code
    return default if default in enabled else settings.LANGUAGE_CODE


class PramanixLanguageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            lang = pick_language(request)
        except Exception:  # noqa: BLE001 - tables may not exist yet during setup
            lang = settings.LANGUAGE_CODE
        translation.activate(lang)
        request.LANGUAGE_CODE = lang
        response = self.get_response(request)
        response.headers.setdefault("Content-Language", lang)
        translation.deactivate()
        return response
