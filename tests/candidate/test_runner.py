"""Runner: start/answer/resume (TST-02..06), deadlines (PRC-10), no-back (PRC-09), takeover (ACH-04),
focus limit (ACH-02), event dedupe (PRD 8.9), snapshots (PRC-12)."""
from datetime import timedelta

from django.utils import timezone
from django_tenants.utils import tenant_context

from apps.testing.models import Answer, Attempt, AttemptQuestion, Consent, ProctoringEvent

from .conftest import attempt_of


def _opts(r):
    return [o["id"] for o in r.json()["question"]["options"]]


def test_landing_requires_signin_with_email_prefilled(build, public_client):
    ns = build(email="land@example.com")
    r = public_client.get(ns.base)
    assert r.status_code == 302 and "/candidate/login/" in r["Location"] and "land%40example.com" in r["Location"]


def test_landing_wrong_account_and_invalid_token(build, signin):
    ns = build(email="owner@example.com")
    other = build(email="intruder@example.com")
    c = signin(other.cand)
    assert c.get(ns.base).status_code == 403
    assert c.get(f"/t/{ns.slug}/not-a-real-token/").status_code == 404


def test_landing_shows_rules_and_consent(build, signin):
    ns = build(email="rules@example.com")
    c = signin(ns.cand)
    html = c.get(ns.base).content.decode()
    assert ns.assessment.title in html and "data-start-btn disabled" in html and "fullscreen" in html


def test_start_answer_resume(build, signin, runner):
    ns = build(email="run@example.com", mcq=4)
    c = signin(ns.cand)
    rr = runner(c, ns.base)
    assert c.post(ns.base + "start/", {}).status_code == 302  # no consent -> back to landing
    with tenant_context(ns.client):
        assert not Attempt.objects.filter(invitation=ns.inv).exists()
    rr.start()
    a = attempt_of(ns)
    with tenant_context(ns.client):
        assert AttemptQuestion.objects.filter(attempt=a).count() == 4
        assert len(a.question_order) == 4 and len(a.option_orders) == 4
        assert Consent.objects.get(invitation=ns.inv).accepted_at
        ns.inv.refresh_from_db()
        assert ns.inv.status == "in_progress"
    assert c.get(ns.base + "test/").status_code == 200
    st = rr.handshake()
    assert st["total"] == 4 and st["remaining_ms"] > 0
    r = rr.post("api/goto/", {"seq": 1})
    assert r.status_code == 200 and "is_correct" not in r.content.decode()
    oid = _opts(r)[2]
    r = rr.post("api/answer/", {"seq": 1, "selected": [oid], "time_ms": 4000})
    assert r.status_code == 200 and r.json()["answered"]
    assert rr.post("api/answer/", {"seq": 1, "selected": ["bogus"]}).status_code == 400
    rr.post("api/goto/", {"seq": 3})
    rr.post("api/mark/", {"seq": 3, "marked": True})
    # refresh: same tab keeps its session key; resumes at the last question with time running
    st2 = rr.handshake(prev=rr.key)
    assert st2["current_seq"] == 3 and st2["palette"][0]["answered"] and st2["palette"][2]["marked"]
    r = rr.post("api/goto/", {"seq": 1})
    assert r.json()["question"]["selected"] == [oid]
    with tenant_context(ns.client):
        assert Answer.objects.get(attempt=a).selected == [oid]
        assert not ProctoringEvent.objects.filter(attempt=a, type="session_replaced").exists()
    # submit -> submitted screen; cannot reopen (TST-06)
    r = rr.post("api/submit/")
    assert r.status_code == 200 and r.json()["redirect"].endswith("/done/")
    assert c.get(ns.base + "done/").status_code == 200
    assert c.get(ns.base + "test/").status_code == 302
    assert rr.post("api/answer/", {"seq": 2, "selected": []}).status_code == 409


def test_deadline_rejects_late_answer_and_auto_submits(build, signin, runner):
    ns = build(email="late@example.com")
    c = signin(ns.cand)
    rr = runner(c, ns.base)
    rr.start()
    rr.handshake()
    r = rr.post("api/goto/", {"seq": 1})
    oid = _opts(r)[0]
    with tenant_context(ns.client):
        Attempt.objects.filter(invitation=ns.inv).update(deadline_at=timezone.now() - timedelta(seconds=10))
    r = rr.post("api/answer/", {"seq": 1, "selected": [oid]})
    assert r.status_code == 410 and r.json()["error"] == "time_up"
    a = attempt_of(ns)
    assert a.status == "submitted" and a.submit_reason == "timeout"
    with tenant_context(ns.client):
        assert not Answer.objects.filter(attempt=a).exclude(selected=[]).exists()


def test_auto_submit_overdue_task(build, signin, runner):
    from apps.testing.tasks import auto_submit_overdue_all

    ns = build(email="sweep@example.com")
    c = signin(ns.cand)
    runner(c, ns.base).start()
    with tenant_context(ns.client):
        Attempt.objects.filter(invitation=ns.inv).update(deadline_at=timezone.now() - timedelta(minutes=1))
    assert auto_submit_overdue_all() >= 1
    assert attempt_of(ns).submit_reason == "timeout"


def test_expired_invitation_cannot_start(build, signin):
    ns = build(email="old@example.com", expires_hours=-1)
    c = signin(ns.cand)
    assert b"expired" in c.get(ns.base).content
    c.post(ns.base + "start/", {"consent": "1"})
    with tenant_context(ns.client):
        assert not Attempt.objects.filter(invitation=ns.inv).exists()


def test_no_back_and_per_question_timer_enforced(build, signin, runner):
    ns = build(email="nb@example.com", mcq=3, profile={"no_back_navigation": True, "per_question_timer": True})
    c = signin(ns.cand)
    rr = runner(c, ns.base)
    rr.start()
    rr.handshake()
    r1 = rr.post("api/goto/", {"seq": 1})
    assert r1.json()["question"]["question_remaining_ms"] > 0
    oid = _opts(r1)[0]
    assert rr.post("api/goto/", {"seq": 3}).status_code == 409  # must go in order
    assert rr.post("api/goto/", {"seq": 2}).status_code == 200
    assert rr.post("api/goto/", {"seq": 1}).json()["error"] == "no_back"
    assert rr.post("api/answer/", {"seq": 1, "selected": [oid]}).status_code == 409
    # per-question deadline passes on question 2 -> answer rejected
    a = attempt_of(ns)
    with tenant_context(ns.client):
        AttemptQuestion.objects.filter(attempt=a, sequence=2).update(deadline_at=timezone.now() - timedelta(seconds=10))
    r = rr.post("api/answer/", {"seq": 2, "selected": []})
    assert r.status_code == 409 and r.json()["error"] == "question_locked"


def test_single_session_takeover(build, signin, runner):
    ns = build(email="two@example.com")
    first = runner(signin(ns.cand), ns.base)
    first.start()
    first.handshake()
    second = runner(signin(ns.cand), ns.base)
    second.handshake()  # new window, no previous key -> takes over
    r = first.post("api/goto/", {"seq": 1})
    assert r.status_code == 409 and r.json()["error"] == "session_replaced"
    assert second.post("api/goto/", {"seq": 1}).status_code == 200
    with tenant_context(ns.client):
        a = Attempt.objects.get(invitation=ns.inv)
        assert ProctoringEvent.objects.filter(attempt=a, type="session_replaced").count() == 1
        assert a.sessions.filter(end_reason="replaced").count() == 1


def test_ip_change_recorded(build, signin, runner):
    ns = build(email="ip@example.com")
    rr = runner(signin(ns.cand), ns.base)
    rr.start()
    rr.handshake()
    rr.post("api/goto/", {"seq": 1}, REMOTE_ADDR="10.9.8.7")
    with tenant_context(ns.client):
        assert ProctoringEvent.objects.filter(attempt__invitation=ns.inv, type="ip_change").exists()


def test_focus_limit_auto_submits_server_side(build, signin, runner):
    ns = build(email="focus@example.com", profile={"max_focus_events": 3})
    rr = runner(signin(ns.cand), ns.base)
    rr.start()
    rr.handshake()
    r = rr.post("api/events/", {"events": [{"id": "e1", "type": "tab_switch", "seq": 1},
                                           {"id": "e2", "type": "window_blur", "seq": 1}]})
    assert r.json()["focus_events"] == 2 and not r.json()["submitted"]
    r = rr.post("api/events/", {"events": [{"id": "e3", "type": "tab_switch", "seq": 2}]})
    assert r.json()["submitted"] and r.json()["redirect"].endswith("/done/")
    a = attempt_of(ns)
    assert a.status == "submitted" and a.submit_reason == "focus_limit"


def test_events_dedupe_and_filtering(build, signin, runner):
    ns = build(email="dedupe@example.com")
    rr = runner(signin(ns.cand), ns.base)
    rr.start()
    rr.handshake()
    batch = [{"id": "x1", "type": "paste_attempt", "seq": 1, "detail": {"length": 40}},
             {"id": "x2", "type": "session_replaced"},  # server-only: ignored
             {"id": "x3", "type": "no_face"},  # layer 2 off: ignored
             {"id": "x4", "type": "made_up"}]
    r1 = rr.post("api/events/", {"events": batch})
    r2 = rr.post("api/events/", {"events": batch[:1]})
    assert r1.json()["accepted"] == 1 and r2.json()["duplicates"] == 1
    with tenant_context(ns.client):
        evs = ProctoringEvent.objects.filter(attempt__invitation=ns.inv)
        assert evs.count() == 1 and evs[0].type == "paste_attempt" and evs[0].severity == "low"
        assert evs[0].detail == {"length": 40} and evs[0].question_seq == 1


def test_fast_answer_flag(build, signin, runner):
    ns = build(email="fast@example.com", difficulty="hard")
    rr = runner(signin(ns.cand), ns.base)
    rr.start()
    rr.handshake()
    oid = _opts(rr.post("api/goto/", {"seq": 1}))[0]
    rr.post("api/answer/", {"seq": 1, "selected": [oid]})
    with tenant_context(ns.client):
        assert ProctoringEvent.objects.filter(attempt__invitation=ns.inv, type="fast_answer").count() == 1


def test_proctored_flow_photo_snapshot_pause(build, signin, runner):
    from apps.core.storage import TenantStorage

    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 2000
    ns = build(email="cam@example.com", profile={"layer2_enabled": True, "snapshot_interval_sec": 30})
    c = signin(ns.cand)
    r = c.post(ns.base + "start/", {"consent": "1"})
    assert r["Location"].endswith("/check/")
    assert c.get(ns.base + "check/").status_code == 200
    from django.core.files.uploadedfile import SimpleUploadedFile

    r = c.post(ns.base + "start/", {"consent": "1", "system_check": "1", "screen_count": "1",
                                     "screens_detectable": "1",
                                     "photo": SimpleUploadedFile("r.jpg", jpeg, content_type="image/jpeg")})
    assert r["Location"].endswith("/test/")
    a = attempt_of(ns)
    assert a.reference_photo_path == f"proctoring/{a.pk}/reference.jpg"
    assert a.proctoring["environment"]["second_monitor_detectable"] is True
    rr = runner(c, ns.base)
    rr.handshake()
    r = c.post(ns.base + "api/snapshot/", {"kind": "no_face", "id": "s1", "seq": "1",
                                           "file": SimpleUploadedFile("s.jpg", jpeg, content_type="image/jpeg")},
               HTTP_X_ATTEMPT_SESSION=rr.key)
    assert r.status_code == 200
    with tenant_context(ns.client):
        ev = ProctoringEvent.objects.get(attempt=a, type="no_face")
        assert ev.snapshot_path.startswith(f"proctoring/{a.pk}/") and ev.snapshot_path.endswith(".jpg")
        assert TenantStorage().exists(ev.snapshot_path)
    big = SimpleUploadedFile("b.jpg", jpeg + b"0" * 70000, content_type="image/jpeg")
    assert c.post(ns.base + "api/snapshot/", {"file": big}, HTTP_X_ATTEMPT_SESSION=rr.key).status_code == 413
    # camera stopped -> paused, answers refused until resumed
    rr.post("api/pause/", {"reason": "camera_stopped"})
    oid = _opts(rr.post("api/goto/", {"seq": 1}))[0]
    assert rr.post("api/answer/", {"seq": 1, "selected": [oid]}).status_code == 423
    rr.post("api/resume/")
    assert rr.post("api/answer/", {"seq": 1, "selected": [oid]}).status_code == 200


def test_consent_decline_notifies_hr(build, signin):
    from django.core import mail

    ns = build(email="no@example.com", profile={"layer3_enabled": True})
    c = signin(ns.cand)
    c.post(ns.base + "start/", {"consent": "1"})
    mail.outbox.clear()
    c.post(ns.base + "decline/")
    with tenant_context(ns.client):
        ns.inv.refresh_from_db()
        assert ns.inv.consent_declined_at and Consent.objects.get(invitation=ns.inv).declined_at
        assert not Attempt.objects.filter(invitation=ns.inv).exists()
    assert any("hr@acme.test" in m.to for m in mail.outbox)


def test_runner_on_tenant_host(build, signin, runner):
    ns = build(email="dedicated@example.com")
    rr = runner(signin(ns.cand, host="acme.localhost"), ns.base)
    rr.start()
    assert rr.handshake()["total"] == 3
    # slug of another tenant on this host is not served
    other = signin(ns.cand, host="beta.localhost")
    assert other.get(ns.base).status_code == 404


def test_start_passes_real_csrf_origin_check(build, signin):
    """Regression: the runner sent Referrer-Policy: no-referrer, so Chrome posted `Origin: null` and the
    consent form failed Django's CSRF origin check (403). The browser-like client below enforces CSRF."""
    ns = build(email="csrf@example.com")
    c = signin(ns.cand)
    c.handler.enforce_csrf_checks = True
    landing = c.get(ns.base)
    assert landing["Referrer-Policy"] == "same-origin"
    token = c.cookies["csrftoken"].value
    r = c.post(ns.base + "start/", {"consent": "1", "csrfmiddlewaretoken": token}, HTTP_ORIGIN="http://localhost")
    assert r.status_code == 302 and r["Location"].endswith("/test/")
    # and what Chrome sends under no-referrer must indeed be refused, proving the check is live
    r = c.post(ns.base + "start/", {"consent": "1", "csrfmiddlewaretoken": token}, HTTP_ORIGIN="null")
    assert r.status_code == 403
