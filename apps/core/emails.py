"""Branded transactional email. Templates: templates/emails/<name>.html.

Delivery route per organisation (Settings -> Email delivery, apps.org.models.SmtpConfig):
- platform: the install's SMTP settings from .env (EMAIL_HOST, ...)
- custom:   the organisation's own SMTP server (password stored AES-GCM encrypted)
- off:      nothing is sent; callers get False and HR shares links by hand
Public-schema emails (candidate OTP, platform mail) always use the platform route.
"""
from __future__ import annotations

import html as _html
import logging
import re
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import connection as db_connection
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.html import strip_tags

log = logging.getLogger(__name__)

SMTP_TIMEOUT = 20


def html_to_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    text = re.sub(r'(?is)<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', r"\2 (\1)", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|h[1-6]|li|table)>", "\n", text)
    text = _html.unescape(strip_tags(text))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --------------------------------------------------------------------------------------------- routing
def _org_config():
    """The current tenant's SmtpConfig, or None in the public schema / before the table exists."""
    if getattr(db_connection, "schema_name", "public") == "public":
        return None
    try:
        from apps.org.models import SmtpConfig

        return SmtpConfig.get_cached()
    except Exception:  # noqa: BLE001 - never block mail on a settings lookup
        log.exception("could not load smtp_config; using platform email")
        return None


def email_delivery_off() -> bool:
    cfg = _org_config()
    return bool(cfg and cfg.mode == "off")


def smtp_connection(cfg, password: str | None):
    return get_connection(
        "django.core.mail.backends.smtp.EmailBackend", fail_silently=False,
        host=cfg.host, port=cfg.port, username=cfg.username or None, password=password or None,
        use_tls=cfg.security == "starttls", use_ssl=cfg.security == "ssl", timeout=SMTP_TIMEOUT)


def custom_from(cfg) -> str:
    address = cfg.from_email or cfg.username
    name = cfg.from_name
    if not name:
        try:
            from apps.org.models import OrgSettings

            name = OrgSettings.get_cached().org_name
        except Exception:  # noqa: BLE001
            name = ""
    return formataddr((name, address)) if name else address


def _password(cfg) -> str:
    from apps.core.security import decrypt

    return decrypt(cfg.password_enc) if cfg.password_enc else ""


def _platform_from() -> str:
    """Platform address, shown with the organisation's name when sent on behalf of a tenant."""
    name, addr = parseaddr(settings.DEFAULT_FROM_EMAIL)
    if getattr(db_connection, "schema_name", "public") != "public":
        try:
            from apps.org.models import OrgSettings

            org = OrgSettings.get_cached().org_name
            if org:
                return formataddr((f"{org} via Pramanix", addr))
        except Exception:  # noqa: BLE001
            pass
    return settings.DEFAULT_FROM_EMAIL


# --------------------------------------------------------------------------------------------- sending
def send_email(to: str, subject: str, template: str, context: dict, language: str | None = None) -> bool:
    cfg = _org_config()
    if cfg and cfg.mode == "off":
        log.info("email not sent (delivery is off for this organisation) template=%s", template)
        return False
    lang = language or translation.get_language() or settings.LANGUAGE_CODE
    with translation.override(lang):
        html = render_to_string(f"emails/{template}.html", {"subject": subject, **context})
    text = html_to_text(html)

    if cfg and cfg.mode == "custom" and cfg.host:
        try:
            msg = EmailMultiAlternatives(subject, text, custom_from(cfg), [to],
                                         reply_to=[cfg.reply_to] if cfg.reply_to else None,
                                         connection=smtp_connection(cfg, _password(cfg)))
            msg.attach_alternative(html, "text/html")
            msg.send()
            return True
        except Exception:  # noqa: BLE001
            log.exception("email send via organisation SMTP failed template=%s", template)
            if not cfg.fallback_to_platform:
                return False

    msg = EmailMultiAlternatives(subject, text, _platform_from(), [to])
    msg.attach_alternative(html, "text/html")
    try:
        msg.send()
        return True
    except Exception:  # noqa: BLE001
        log.exception("email send failed template=%s", template)
        return False


def send_test_email(cfg, password: str | None, to: str) -> tuple[bool, str]:
    """Send a test message with an unsaved/saved SMTP config. Returns (ok, message) without the password."""
    from django.utils.translation import gettext as _

    if not cfg.host:
        return False, _("Enter the SMTP host first.")
    try:
        msg = EmailMultiAlternatives(
            _("Pramanix test email"),
            _("This is a test email from Pramanix. Your SMTP settings work."),
            custom_from(cfg), [to], reply_to=[cfg.reply_to] if cfg.reply_to else None,
            connection=smtp_connection(cfg, password))
        msg.send()
    except Exception as exc:  # noqa: BLE001
        text = f"{type(exc).__name__}: {exc}"[:300]
        if password:
            text = text.replace(password, "••••")
        return False, text
    return True, _("Test email sent to %(to)s. Check the inbox (and spam folder).") % {"to": to}
