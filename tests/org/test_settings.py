"""S10/S12/S13/S15 settings: validation ranges, logo rules, report mode, AI key handling, access."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.audit.models import AuditLog
from apps.org.models import DEFAULT_INTEGRITY_WEIGHTS, LlmConfig, OrgSettings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SAFE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#123"/></svg>'


def test_settings_pages_render(admin_client):
    for path in ["/settings/", "/settings/language/", "/settings/defaults/", "/settings/integrity/",
                 "/settings/proctoring/", "/settings/visibility/", "/settings/retention/", "/settings/ai/",
                 "/settings/usage/"]:
        r = admin_client.get(path)
        assert r.status_code == 200, path


def test_unknown_section_404(admin_client):
    assert admin_client.get("/settings/nope/").status_code == 404


def test_hr_cannot_open_settings(hr_client):
    assert hr_client.get("/settings/").status_code == 403
    assert hr_client.get("/settings/ai/").status_code == 403


@pytest.mark.parametrize("data,ok", [
    ({"default_duration_min": 9}, False), ({"default_duration_min": 181}, False),
    ({"default_pass_threshold": 29}, False), ({"default_pass_threshold": 91}, False),
    ({"default_link_validity_hours": 23}, False), ({"default_link_validity_hours": 337}, False),
    ({"bank_mix_pct": 101}, False), ({}, True),
])
def test_defaults_ranges(admin_client, data, ok):
    base = {"default_duration_min": 45, "default_pass_threshold": 70, "bank_mix_pct": 40,
            "default_link_validity_hours": 48, "negative_marking": "on"}
    r = admin_client.post("/settings/defaults/", {**base, **data})
    s = OrgSettings.get_solo()
    if ok:
        assert r.status_code == 302
        assert (s.default_duration_min, s.default_pass_threshold, s.negative_marking) == (45, 70, True)
        log = AuditLog.objects.filter(action="org.settings_updated").latest("created_at")
        assert "default_duration_min" in log.detail["changed"]
    else:
        assert r.status_code == 200
        assert s.default_duration_min == 30


def _integrity_post(**over):
    data = {"max_focus_events": 3, **{f"w_{k}": v for k, v in DEFAULT_INTEGRITY_WEIGHTS.items()}}
    data.update(over)
    return data


def test_focus_events_range_and_weights(admin_client):
    assert admin_client.post("/settings/integrity/", _integrity_post(max_focus_events=11)).status_code == 200
    assert admin_client.post("/settings/integrity/", _integrity_post(max_focus_events=0)).status_code == 200
    r = admin_client.post("/settings/integrity/", _integrity_post(max_focus_events=5, w_tab_switch=12))
    assert r.status_code == 302
    s = OrgSettings.get_solo()
    assert s.max_focus_events == 5 and s.integrity_weights["tab_switch"] == 12
    assert s.proctoring_defaults["max_focus_events"] == 5
    admin_client.post("/settings/integrity/", {"action": "reset_weights"})
    assert OrgSettings.get_solo().integrity_weights == DEFAULT_INTEGRITY_WEIGHTS


def test_proctoring_ranges(admin_client):
    base = {"layer1_enabled": "on", "layer2_enabled": "on", "snapshot_interval_sec": 40, "layer4_enabled": "on",
            "shuffle": "on", "proctoring_retention_days": 60}
    assert admin_client.post("/settings/proctoring/", {**base, "proctoring_retention_days": 6}).status_code == 200
    assert admin_client.post("/settings/proctoring/", {**base, "proctoring_retention_days": 181}).status_code == 200
    assert admin_client.post("/settings/proctoring/", {**base, "snapshot_interval_sec": 20}).status_code == 200
    assert admin_client.post("/settings/proctoring/", base).status_code == 302
    s = OrgSettings.get_solo()
    assert s.proctoring_retention_days == 60
    assert s.proctoring_defaults["layer2_enabled"] is True and s.proctoring_defaults["snapshot_interval_sec"] == 40
    assert s.proctoring_defaults["layer3_enabled"] is False


def test_retention_range(admin_client):
    assert admin_client.post("/settings/retention/", {"retention_days": 29}).status_code == 200
    assert admin_client.post("/settings/retention/", {"retention_days": 731}).status_code == 200
    assert admin_client.post("/settings/retention/", {"retention_days": 365}).status_code == 302
    assert OrgSettings.get_solo().retention_days == 365
    r = admin_client.get("/settings/retention/preview/?retention_days=90")
    assert r.status_code == 200 and b"90" in r.content


def test_language_requires_one_and_adds_default(admin_client):
    r = admin_client.post("/settings/language/", {"default_language": "hi", "timezone": "Asia/Kolkata"})
    assert r.status_code == 200
    r = admin_client.post("/settings/language/", {"default_language": "hi", "enabled_languages": ["en", "ar"],
                                                  "timezone": "Asia/Kolkata"})
    assert r.status_code == 302
    s = OrgSettings.get_solo()
    assert s.default_language == "hi" and set(s.enabled_languages) == {"hi", "en", "ar"}


# ------------------------------------------------------------------ logo
def _general(**extra):
    return {"display_name": "Acme Hiring", "brand_color": "#112233", "report_footer": "", "hr_contact_email": "",
            **extra}


def test_brand_color_validation(admin_client):
    assert admin_client.post("/settings/", _general(brand_color="red")).status_code == 200
    assert admin_client.post("/settings/", _general()).status_code == 302
    assert OrgSettings.get_solo().brand_color == "#112233"


def test_logo_png_upload_and_serve(admin_client, media_root):
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.png", PNG, "image/png")))
    assert r.status_code == 302
    s = OrgSettings.get_solo()
    assert s.logo_path == "branding/logo.png"
    assert (media_root / "pmx-acme" / "branding" / "logo.png").exists()
    r = admin_client.get("/settings/logo/")
    assert r.status_code == 200 and r["Content-Type"] == "image/png"
    assert "max-age" in r["Cache-Control"] and r["ETag"]
    r2 = admin_client.get("/settings/logo/", HTTP_IF_NONE_MATCH=r["ETag"])
    assert r2.status_code == 304


def test_logo_safe_svg_accepted(admin_client, media_root):
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.svg", SAFE_SVG, "image/svg+xml")))
    assert r.status_code == 302
    r = admin_client.get("/settings/logo/")
    assert r["Content-Type"] == "image/svg+xml" and "default-src 'none'" in r["Content-Security-Policy"]


@pytest.mark.parametrize("svg", [
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><rect onclick="x()"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:x="http://www.w3.org/1999/xlink"><a x:href="javascript:alert(1)"><rect/></a></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div/></foreignObject></svg>',
    b'<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>',
    b'<html><body/></html>',
])
def test_logo_svg_rejected(admin_client, media_root, svg):
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.svg", svg, "image/svg+xml")))
    assert r.status_code == 200
    assert OrgSettings.get_solo().logo_path == ""


def test_logo_size_and_type(admin_client, media_root):
    big = PNG + b"\x00" * (1024 * 1024)
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.png", big, "image/png")))
    assert r.status_code == 200 and "1 MB" in r.content.decode()
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.jpg", b"\xff\xd8\xff" + b"0" * 20)))
    assert r.status_code == 200
    r = admin_client.post("/settings/", _general(logo=SimpleUploadedFile("logo.png", b"not a png")))
    assert r.status_code == 200
    assert OrgSettings.get_solo().logo_path == ""


def test_logo_404_without_logo(anon_tenant_client):
    assert anon_tenant_client.get("/settings/logo/").status_code == 404


# ------------------------------------------------------------------ AI provider
AI_POST = {"mode": "custom", "provider": "openai_compatible", "base_url": "https://llm.example.com/v1",
           "api_version": "", "model_small": "small-1", "model_large": "large-1", "model_embedding": "emb-1",
           "fallback_to_platform": "on"}


def test_ai_key_encrypted_and_never_rendered(admin_client):
    secret = "sk-test-SECRET-123456"
    r = admin_client.post("/settings/ai/", {**AI_POST, "api_key": secret})
    assert r.status_code == 302
    cfg = LlmConfig.get_solo()
    assert cfg.mode == "custom" and cfg.api_key_enc.startswith("v1:") and secret not in cfg.api_key_enc
    from apps.core.security import decrypt

    assert decrypt(cfg.api_key_enc) == secret
    page = admin_client.get("/settings/ai/").content.decode()
    assert secret not in page and "saved" in page
    log = AuditLog.objects.filter(action="org.settings_updated", entity_type="llm_config").latest("created_at")
    assert secret not in str(log.detail) and log.detail["changed"]["api_key"] == "replaced"
    # saving again without a key keeps the stored one
    admin_client.post("/settings/ai/", {**AI_POST, "model_small": "small-2"})
    cfg2 = LlmConfig.get_solo()
    assert cfg2.model_small == "small-2" and decrypt(cfg2.api_key_enc) == secret


def test_ai_custom_requires_fields(admin_client):
    r = admin_client.post("/settings/ai/", {**AI_POST, "base_url": "", "model_small": ""})
    assert r.status_code == 200
    assert LlmConfig.get_solo().mode == "platform"
    r = admin_client.post("/settings/ai/", {**AI_POST})  # no key saved, none given
    assert r.status_code == 200


def test_ai_test_connection_uses_saved_key(admin_client, monkeypatch):
    admin_client.post("/settings/ai/", {**AI_POST, "api_key": "sk-abc-999"})
    seen = {}

    def fake_test(cfg, api_key=None):
        seen["key"], seen["provider"] = api_key, cfg.provider
        return True, "Connected with sk-abc-999"

    import sys
    import types

    monkeypatch.setitem(sys.modules, "apps.ai.provider", types.SimpleNamespace(test_connection=fake_test))
    r = admin_client.post("/settings/ai/test/", {**AI_POST})
    body = r.content.decode()
    assert r.status_code == 200 and "Connection works" in body
    assert seen == {"key": "sk-abc-999", "provider": "openai_compatible"}
    assert "sk-abc-999" not in body
    assert LlmConfig.get_solo().last_test_ok is True


def test_usage_page_counts(admin_client, tenant):
    from apps.ai.models import LlmCall

    LlmCall.objects.create(feature="jd_extract", provider="fake", model="m", tokens_in=100, tokens_out=50)
    tenant.limits = {"ai_calls_per_month": 10}
    tenant.save()
    r = admin_client.get("/settings/usage/")
    assert r.status_code == 200
    assert r.context["usage"]["ai_calls"] == 1 and r.context["usage"]["ai_tokens"] == 150
    assert r.context["limits"][0]["percent"] == 10

