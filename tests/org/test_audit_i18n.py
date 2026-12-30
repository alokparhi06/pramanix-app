"""Audit UI (DAT-01), dashboard rendering, language policy, and the pure-Python i18n tooling."""
import polib
import pytest
from django.core.management import call_command

from apps.audit.models import AuditLog
from apps.org import i18n_tools
from apps.org.models import OrgSettings


# ------------------------------------------------------------------ audit UI
def test_audit_list_admin_only(admin_client, hr_client):
    assert hr_client.get("/audit/").status_code == 403
    assert hr_client.get("/audit/export.csv").status_code == 403
    assert admin_client.get("/audit/").status_code == 200


def test_audit_filters_and_detail(admin_client, admin_user):
    AuditLog.objects.create(actor_type="user", actor_email="admin@acme.test", action="org.settings_updated",
                            entity_type="org_settings", entity_id="1", detail={"changed": {"brand_color": "x"}})
    AuditLog.objects.create(actor_type="user", actor_email="hr@acme.test", action="hiring.jd_created",
                            entity_type="job_descriptions", entity_id="9")
    r = admin_client.get("/audit/?action=org.")
    logs = [row["log"] for row in r.context["rows"]]
    assert logs and all(log.action.startswith("org.") for log in logs)
    assert "brand_color" in r.content.decode()  # pretty JSON in the drawer template
    r = admin_client.get("/audit/?actor=hr@")
    assert [row["log"].action for row in r.context["rows"]] == ["hiring.jd_created"]
    r = admin_client.get("/audit/?entity=job_descriptions&date_from=2000-01-01&date_to=2999-01-01")
    assert len(r.context["rows"]) == 1


def test_audit_pagination(admin_client):
    AuditLog.objects.bulk_create([AuditLog(actor_type="system", action=f"x.a{i}") for i in range(60)])
    r = admin_client.get("/audit/")
    assert len(r.context["rows"]) == 50 and r.context["page"].has_next()
    assert len(admin_client.get("/audit/?page=2").context["rows"]) >= 10


def test_audit_csv_export(admin_client):
    AuditLog.objects.create(actor_type="user", actor_email="a@acme.test", action="org.settings_updated",
                            detail={"k": "v"})
    r = admin_client.get("/audit/export.csv?action=org.")
    body = b"".join(r.streaming_content).decode("utf-8-sig")
    assert r["Content-Type"].startswith("text/csv")
    assert "org.settings_updated" in body and "created_at" in body.splitlines()[0]
    assert AuditLog.objects.filter(action="audit.exported").exists()


def test_audit_cross_tenant_isolation(admin_client, other_tenant):
    from django_tenants.utils import schema_context

    with schema_context(other_tenant.schema_name):
        AuditLog.objects.create(actor_type="user", actor_email="spy@beta.test", action="beta.secret")
    r = admin_client.get("/audit/")
    assert "beta.secret" not in r.content.decode()


# ------------------------------------------------------------------ dashboard
def test_dashboard_renders_empty(admin_client):
    r = admin_client.get("/")
    body = r.content.decode()
    assert r.status_code == 200
    assert "Getting started" in body and "/jds/new/" in body and "/assessments/new/" in body
    assert 'data-count="0"' in body


def test_dashboard_for_hr(hr_client):
    assert hr_client.get("/").status_code == 200


def test_dashboard_requires_login(anon_tenant_client):
    assert anon_tenant_client.get("/").status_code == 302


# ------------------------------------------------------------------ language policy
def test_org_default_language_drives_request(admin_client):
    s = OrgSettings.get_solo()
    s.default_language, s.enabled_languages = "hi", ["hi", "en"]
    s.save()
    r = admin_client.get("/settings/")
    assert r["Content-Language"] == "hi"
    assert '<html lang="hi" dir="ltr">' in r.content.decode()


def test_arabic_is_rtl(admin_client):
    s = OrgSettings.get_solo()
    s.default_language, s.enabled_languages = "ar", ["ar"]
    s.save()
    r = admin_client.get("/")
    assert r["Content-Language"] == "ar"
    assert 'dir="rtl"' in r.content.decode()


def test_disabled_language_cookie_ignored(admin_client):
    s = OrgSettings.get_solo()
    s.default_language, s.enabled_languages = "en", ["en"]
    s.save()
    admin_client.cookies["pmx_lang"] = "fr"
    assert admin_client.get("/")["Content-Language"] == "en"


# ------------------------------------------------------------------ i18n tooling
TEMPLATE = """{% load i18n %}
<h1>{% translate "Hello world" %}</h1>
<p>{% trans 'Old style' %}</p>
<p>{% translate "Menu" context "navigation" %}</p>
{% blocktranslate with name=user.name trimmed %}
  Welcome back,
  {{ name }}
{% endblocktranslate %}
{% blocktranslate count n=items|length %}{{ n }} item{% plural %}{{ n }} items{% endblocktranslate %}
{% blocktranslate context "greeting" %}Hi there{% endblocktranslate %}
"""

PY = '''
from django.utils.translation import gettext as _, gettext_lazy, ngettext, pgettext
A = _("Plain string")
B = gettext_lazy("Lazy " "joined")
C = ngettext("%(n)d file", "%(n)d files", 2)
D = pgettext("verb", "Open")
E = _(variable)
'''


def test_extract_template_strings():
    msgs = {(m.msgctxt, m.msgid): m for m in i18n_tools.extract_from_template(TEMPLATE, "t.html")}
    assert (None, "Hello world") in msgs and (None, "Old style") in msgs
    assert ("navigation", "Menu") in msgs
    assert (None, "Welcome back, %(name)s") in msgs
    plural = msgs[(None, "%(n)s item")]
    assert plural.msgid_plural == "%(n)s items"
    assert ("greeting", "Hi there") in msgs


def test_extract_python_strings():
    msgs = {(m.msgctxt, m.msgid): m for m in i18n_tools.extract_from_python(PY, "x.py")}
    assert (None, "Plain string") in msgs and (None, "Lazy joined") in msgs
    assert msgs[(None, "%(n)d file")].msgid_plural == "%(n)d files"
    assert ("verb", "Open") in msgs
    assert len(msgs) == 4


def test_extract_finds_real_templates():
    catalog = i18n_tools.extract_catalog()
    keys = {k[1] for k in catalog}
    assert "Organisation settings" in keys and "Audit log" in keys and "Getting started" in keys


def test_merge_keeps_translations_and_marks_obsolete(tmp_path, settings):
    settings.LOCALE_PATHS = [tmp_path]
    m1 = i18n_tools.extract_from_template(TEMPLATE, "t.html")
    cat = {}
    for m in m1:
        i18n_tools._add(cat, m)
    i18n_tools.merge_po("hi", cat)
    po = polib.pofile(str(i18n_tools.po_path("hi")))
    po.find("Hello world").msgstr = "नमस्ते दुनिया"
    po.save()
    cat.pop((None, "Old style"))
    stats = i18n_tools.merge_po("hi", cat)
    po = polib.pofile(str(i18n_tools.po_path("hi")))
    assert po.find("Hello world").msgstr == "नमस्ते दुनिया"
    assert stats["obsolete"] == 1 and po.find("Old style", include_obsolete_entries=True).obsolete
    assert po.metadata["Plural-Forms"].startswith("nplurals=2")


def test_compile_produces_mo(tmp_path, settings):
    settings.LOCALE_PATHS = [tmp_path]
    cat = {}
    for m in i18n_tools.extract_from_template(TEMPLATE, "t.html"):
        i18n_tools._add(cat, m)
    i18n_tools.merge_po("hi", cat)
    po = polib.pofile(str(i18n_tools.po_path("hi")))
    po.find("Hello world").msgstr = "नमस्ते दुनिया"
    po.save()
    call_command("compile_messages", lang=["hi"])
    mo = i18n_tools.po_path("hi").with_suffix(".mo")
    assert mo.exists()
    assert polib.mofile(str(mo)).find("Hello world").msgstr == "नमस्ते दुनिया"
    status = i18n_tools.translation_status(["en", "hi"])
    assert status[0]["percent"] == 100 and 0 < status[1]["percent"] < 100


def test_translate_ui_preserves_placeholders(tmp_path, settings):
    from apps.org.translate import translate_language

    settings.LOCALE_PATHS = [tmp_path]
    cat = {}
    for m in i18n_tools.extract_from_template(TEMPLATE, "t.html"):
        i18n_tools._add(cat, m)
    i18n_tools.merge_po("hi", cat)

    def fake_provider(lang, strings):
        out = {}
        for s in strings:
            if s == "Welcome back, %(name)s":
                out[s] = "वापसी पर स्वागत है"  # placeholder dropped -> must be skipped
            elif s == "Hi there":
                out[s] = {"text": "नमस्ते", "unsure": True}
            else:
                out[s] = "हि:" + s
        return out

    stats = translate_language("hi", provider=fake_provider)
    po = polib.pofile(str(i18n_tools.po_path("hi")))
    assert po.find("Hello world").msgstr == "हि:Hello world"
    assert po.find("Welcome back, %(name)s").msgstr == ""
    assert "fuzzy" in po.find("Hi there", msgctxt="greeting").flags
    plural = po.find("%(n)s item")
    assert plural.msgstr_plural[0] == "हि:%(n)s item" and plural.msgstr_plural[1] == "हि:%(n)s items"
    assert stats["skipped"] >= 1 and stats["fuzzy"] == 1
    assert i18n_tools.po_path("hi").with_suffix(".mo").exists()


def test_translate_request_is_admin_only_and_audited(tenant, admin_client, hr_client, monkeypatch, django_capture_on_commit_callbacks):
    from apps.org import tasks

    called = []
    monkeypatch.setattr(tasks.translate_language_task, "delay", lambda schema, lang: called.append((schema, lang)))
    assert hr_client.post("/settings/language/translate/", {"language": "hi"}).status_code == 403
    s = OrgSettings.get_solo()
    s.enabled_languages = ["en", "hi"]
    s.save()
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/settings/language/translate/", {"language": "hi"})
    assert r.status_code == 302 and called == [(tenant.schema_name, "hi")]
    assert AuditLog.objects.filter(action="org.translations_requested").exists()
    called.clear()
    admin_client.post("/settings/language/translate/", {"language": "de"})  # not enabled
    assert called == []


@pytest.mark.parametrize("lang,n", [("hi", 2), ("ar", 6), ("ja", 1), ("pt-br", 2)])
def test_plural_forms(lang, n):
    assert i18n_tools.nplurals(lang) == n
