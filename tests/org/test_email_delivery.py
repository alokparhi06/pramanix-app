"""Settings -> Email delivery: platform / own SMTP / off, encrypted password, test email, outbox behaviour."""
import pytest
from django.core import mail

from apps.audit.models import AuditLog
from apps.core import emails
from apps.core.security import decrypt
from apps.org.models import SmtpConfig

GMAIL = {"mode": "custom", "host": "smtp.gmail.com", "port": 587, "security": "starttls",
         "username": "hr@example.com", "from_email": "", "from_name": "Acme Hiring", "reply_to": ""}


@pytest.fixture
def locmem(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


@pytest.fixture
def fake_smtp(monkeypatch):
    """Replace the real SMTP connection with locmem but record the connection arguments."""
    from django.core.mail import get_connection

    seen = {}

    def fake(cfg, password):
        seen.update(host=cfg.host, port=cfg.port, user=cfg.username, password=password,
                    tls=cfg.security == "starttls", ssl=cfg.security == "ssl")
        return get_connection("django.core.mail.backends.locmem.EmailBackend")

    monkeypatch.setattr(emails, "smtp_connection", fake)
    return seen


def test_page_renders_and_hr_blocked(admin_client, hr_client):
    assert admin_client.get("/settings/email/").status_code == 200
    assert hr_client.get("/settings/email/").status_code == 403


def test_save_custom_encrypts_password(admin_client):
    r = admin_client.post("/settings/email/", {**GMAIL, "password": "abcd efgh ijkl mnop"})
    assert r.status_code == 302
    cfg = SmtpConfig.get_solo()
    assert cfg.mode == "custom" and cfg.host == "smtp.gmail.com"
    assert cfg.password_enc and "abcd" not in cfg.password_enc
    assert decrypt(cfg.password_enc) == "abcd efgh ijkl mnop"
    log = AuditLog.objects.filter(action="org.settings_updated").latest("created_at")
    assert log.detail["changed"]["password"] == "replaced" and "abcd" not in str(log.detail)
    # saving again without a password keeps it
    admin_client.post("/settings/email/", {**GMAIL, "from_name": "Acme"})
    assert decrypt(SmtpConfig.get_solo().password_enc) == "abcd efgh ijkl mnop"


@pytest.mark.parametrize("override", [{"host": ""}, {"host": "https://smtp.gmail.com"}, {}])
def test_custom_validation(admin_client, override):
    r = admin_client.post("/settings/email/", {**GMAIL, **override})  # no password saved / given
    assert r.status_code == 200
    assert SmtpConfig.get_solo().mode == "platform"


def test_custom_mode_sends_through_org_smtp(admin_client, locmem, fake_smtp):
    admin_client.post("/settings/email/", {**GMAIL, "password": "app-pass-1234"})
    mail.outbox = []
    assert emails.send_email("cand@example.com", "Hello", "password_reset", {"link": "https://x"}) is True
    assert len(mail.outbox) == 1
    assert mail.outbox[0].from_email == "Acme Hiring <hr@example.com>"
    assert fake_smtp == {"host": "smtp.gmail.com", "port": 587, "user": "hr@example.com",
                         "password": "app-pass-1234", "tls": True, "ssl": False}


def test_custom_failure_falls_back_only_when_enabled(admin_client, locmem, monkeypatch):
    def boom(cfg, password):
        raise OSError("connection refused")

    monkeypatch.setattr(emails, "smtp_connection", boom)
    admin_client.post("/settings/email/", {**GMAIL, "password": "x"})
    mail.outbox = []
    assert emails.send_email("c@example.com", "Hi", "password_reset", {"link": "https://x"}) is False
    assert mail.outbox == []
    admin_client.post("/settings/email/", {**GMAIL, "fallback_to_platform": "on"})
    assert emails.send_email("c@example.com", "Hi", "password_reset", {"link": "https://x"}) is True
    assert len(mail.outbox) == 1 and "via Pramanix" in mail.outbox[0].from_email


def test_off_mode_sends_nothing(admin_client, locmem):
    admin_client.post("/settings/email/", {"mode": "off", "port": 587, "security": "starttls"})
    assert SmtpConfig.get_solo().mode == "off"
    mail.outbox = []
    assert emails.send_email("c@example.com", "Hi", "password_reset", {"link": "https://x"}) is False
    assert mail.outbox == []


def test_off_mode_outbox_rows_are_closed_not_retried(admin_client, locmem):
    from apps.audit.models import Outbox
    from apps.audit.tasks import process_outbox

    admin_client.post("/settings/email/", {"mode": "off", "port": 587, "security": "starttls"})
    row = Outbox.objects.create(event_type="email", payload={"to": "c@example.com", "subject": "s",
                                                             "template": "password_reset", "context": {}})
    stats = process_outbox()
    row.refresh_from_db()
    assert stats["sent"] == 1 and row.processed_at is not None and mail.outbox == []


def test_platform_mode_is_default(locmem):
    mail.outbox = []
    assert emails.send_email("c@example.com", "Hi", "password_reset", {"link": "https://x"}) is True
    assert len(mail.outbox) == 1


def test_send_test_email_uses_saved_password(admin_client, locmem, fake_smtp):
    admin_client.post("/settings/email/", {**GMAIL, "password": "saved-secret-77"})
    r = admin_client.post("/settings/email/test/", {**GMAIL, "test_to": "me@example.com"})
    body = r.content.decode()
    assert r.status_code == 200 and "Test email sent" in body
    assert fake_smtp["password"] == "saved-secret-77" and "saved-secret-77" not in body
    assert mail.outbox[-1].to == ["me@example.com"]
    assert SmtpConfig.get_solo().last_test_ok is True


def test_send_test_email_hides_password_in_errors(admin_client, monkeypatch):
    def boom(cfg, password):
        raise OSError(f"auth failed for {password}")

    monkeypatch.setattr(emails, "smtp_connection", boom)
    r = admin_client.post("/settings/email/test/", {**GMAIL, "password": "typed-secret-9", "test_to": "me@example.com"})
    body = r.content.decode()
    assert "Sending failed" in body and "typed-secret-9" not in body
    assert SmtpConfig.get_solo().last_test_ok is False
