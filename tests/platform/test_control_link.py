"""Install -> Product Admin tasks (heartbeat, catalog sync, outbox, usage)."""
from __future__ import annotations

import json
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.catalog.models import (
    CatalogPlan,
    CatalogPrompt,
    CatalogSetting,
    CatalogSkill,
    CatalogSkillAlias,
    CatalogVersion,
)
from apps.control_link import signing, tasks
from apps.control_link.models import ControlOutbox
from apps.control_link.outbox import enqueue


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data if data is not None else {}
        self.content = json.dumps(self._data).encode()
        self.text = self.content.decode()

    def json(self):
        return self._data


class Calls(list):
    """Recorded outgoing requests; .responses is the queue of canned answers (default 200 {})."""

    responses: list


@pytest.fixture
def control(settings):
    settings.CONTROL_API_URL = "https://admin.example.test"
    calls = Calls()
    calls.responses = []

    def fake_request(method, url, data=None, headers=None, timeout=None):
        calls.append({"method": method, "url": url, "data": data, "headers": headers})
        return calls.responses.pop(0) if calls.responses else FakeResponse()

    with mock.patch("requests.request", side_effect=fake_request):
        yield calls


def test_tasks_skip_without_control_url(db, settings):
    settings.CONTROL_API_URL = ""
    enqueue("usage", {"slug": "acme"})
    with mock.patch("requests.request") as req:
        assert tasks.send_heartbeat() is None
        assert tasks.sync_catalog() is None
        assert tasks.flush_outbox() == 0
        req.assert_not_called()


def test_enqueue_rejects_unknown_type(db):
    with pytest.raises(ValueError):
        enqueue("bogus", {})


def test_heartbeat_signed_payload(db, control, settings):
    payload = tasks.send_heartbeat()
    assert payload["tenants_ok"] >= 2 and payload["queue_depth"] == 0
    assert 0 <= payload["disk_used_pct"] <= 100
    assert payload["app_version"] == settings.APP_VERSION and payload["schema_version"]
    call = control[0]
    assert call["url"] == "https://admin.example.test/api/heartbeat"
    h = call["headers"]
    ok, _ = signing.verify(settings.INTERNAL_API_KEY, "POST", "/api/heartbeat", h[signing.HEADER_TIMESTAMP],
                           call["data"], h[signing.HEADER_SIGNATURE])
    assert ok


def test_heartbeat_failure_is_logged_not_raised(db, control):
    control.responses = [FakeResponse(500, {"error": "x"})]
    assert tasks.send_heartbeat() is None


def test_sync_catalog_upserts_and_tracks_versions(db, control, settings):
    control.responses = [FakeResponse(200, {
        "skills": {"version": 3, "items": [{"name": "Python", "category": "Language", "aliases": ["py", "python3"]}]},
        "prompts": {"version": 2, "items": [{"feature": "extract_jd", "version": 5, "system_prompt": "S",
                                             "user_template": "U {{jd}}", "model_tier": "gen"}]},
        "settings": {"version": 1, "items": [{"key": "judge0.url", "value": {"url": "http://j0"}}]},
        "plans": {"version": 4, "items": [{"code": "growth", "name": "Growth", "hr_seats": 10}]},
    })]
    applied = tasks.sync_catalog()
    assert applied == {"skills": 3, "prompts": 2, "settings": 1, "plans": 4}
    assert "since=skills%3A0%2Cprompts%3A0%2Csettings%3A0%2Cplans%3A0" in control[0]["url"]
    h = control[0]["headers"]
    path = control[0]["url"].replace("https://admin.example.test", "")
    assert signing.verify(settings.INTERNAL_API_KEY, "GET", path, h[signing.HEADER_TIMESTAMP], b"",
                          h[signing.HEADER_SIGNATURE])[0]
    skill = CatalogSkill.objects.get(name="Python")
    assert set(CatalogSkillAlias.objects.filter(skill=skill).values_list("alias", flat=True)) == {"py", "python3"}
    assert CatalogPrompt.objects.get(feature="extract_jd", version=5).model_tier == "gen"
    assert CatalogSetting.objects.get(key="judge0.url").value == {"url": "http://j0"}
    assert CatalogPlan.objects.get(code="growth").hr_seats == 10
    assert CatalogVersion.objects.get(kind="plans").version == 4
    # older version is ignored; since reflects stored versions
    control.responses = [FakeResponse(200, {"plans": {"version": 4, "items": [{"code": "growth", "name": "Old"}]}})]
    assert tasks.sync_catalog() == {}
    assert "plans%3A4" in control[1]["url"]
    assert CatalogPlan.objects.get(code="growth").name == "Growth"


def test_prompt_activation_switches_active_version(db):
    tasks.apply_catalog({"prompts": {"version": 1, "items": [
        {"feature": "f", "version": 1, "system_prompt": "a", "user_template": "b"}]}})
    tasks.apply_catalog({"prompts": {"version": 2, "items": [
        {"feature": "f", "version": 2, "system_prompt": "a2", "user_template": "b2"}]}})
    assert list(CatalogPrompt.objects.filter(feature="f", is_active=True).values_list("version", flat=True)) == [2]


def test_flush_outbox_success_and_retry_backoff(db, control):
    ok = enqueue("usage", {"slug": "acme"})
    bad = enqueue("alias_pending", {"term": "pyhton"})
    control.responses = [FakeResponse(200), FakeResponse(503, {"error": "down"})]
    assert tasks.flush_outbox() == 1
    ok.refresh_from_db()
    bad.refresh_from_db()
    assert ok.sent_at and ok.attempts == 1
    assert bad.sent_at is None and bad.attempts == 1 and "503" in bad.last_error
    assert control[0]["url"].endswith("/api/usage") and control[1]["url"].endswith("/api/aliases")
    assert control[0]["headers"][signing.HEADER_JOB_ID] == str(ok.event_id)
    # backoff: not retried immediately
    assert tasks.flush_outbox() == 0 and len(control) == 2
    ControlOutbox.objects.filter(pk=bad.pk).update(updated_at=timezone.now() - timedelta(minutes=2))
    assert tasks.flush_outbox() == 1
    bad.refresh_from_db()
    assert bad.sent_at and bad.attempts == 2 and bad.last_error == ""


def test_backoff_schedule():
    assert tasks.backoff_seconds(1) == 60
    assert tasks.backoff_seconds(3) == 240
    assert tasks.backoff_seconds(50) == tasks.OUTBOX_MAX_BACKOFF_SECONDS


def test_report_usage_per_tenant(db, settings):
    from django_tenants.utils import schema_context

    with schema_context("t_acme"):
        from apps.ai.models import LlmCall

        LlmCall.objects.create(feature="extract_jd", provider="fake", model="m", tokens_in=100, tokens_out=40)
    ControlOutbox.objects.all().delete()
    assert tasks.report_usage() >= 2
    rows = {r.payload["slug"]: r.payload for r in ControlOutbox.objects.filter(type="usage")}
    acme = rows["acme"]
    assert acme["ai_tokens_in"] == 100 and acme["ai_tokens_out"] == 40 and acme["ai_calls"] == 1
    assert acme["period"] == timezone.now().strftime("%Y-%m")
    assert {"invitations_sent", "candidates_added", "coding_submissions", "storage_mb"} <= set(acme)
    assert rows["beta"]["ai_tokens_in"] == 0
