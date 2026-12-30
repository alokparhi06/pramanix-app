"""S57 coding: draft in cache, Run (visible, max 10, cached), Submit (hidden, max 5, idempotent, COD-12 score)."""
from decimal import Decimal

from django.core.cache import cache
from django_tenants.utils import tenant_context

from apps.ai import judge0
from apps.testing.models import CodingSubmission, SubmissionTestResult

from .conftest import attempt_of


def _coding(build, signin, runner, email):
    ns = build(email=email, mcq=1, coding=1)
    rr = runner(signin(ns.cand), ns.base)
    rr.start()
    rr.handshake()
    r = rr.post("api/goto/", {"seq": 2})  # MCQ section first, coding after
    q = r.json()["question"]
    assert q["section"] == "coding"
    return ns, rr, q


def test_coding_payload_draft_and_run(build, signin, runner, django_capture_on_commit_callbacks):
    ns, rr, q = _coding(build, signin, runner, "code1@example.com")
    assert [lang["code"] for lang in q["languages"]] == ["python", "javascript"]
    assert q["starter"]["python"] == "print(1)" and len(q["examples"]) == 1
    assert "10" not in [e["output"] for e in q["examples"]]  # hidden cases never shown
    assert rr.post("api/code/draft/", {"seq": 2, "language": "python", "source": "x = 1"}).status_code == 200
    assert rr.post("api/code/draft/", {"seq": 2, "language": "cobol", "source": "x"}).status_code == 400
    assert rr.post("api/code/draft/", {"seq": 2, "language": "python", "source": "x" * 70000}).status_code == 413
    q = rr.post("api/goto/", {"seq": 2}).json()["question"]
    assert q["draft"]["source"] == "x = 1"
    with django_capture_on_commit_callbacks(execute=True):
        r = rr.post("api/code/run/", {"seq": 2, "language": "python", "source": "print(3)"})
    assert r.status_code == 202 and r.json()["runs_left"] == 9
    res = rr.get(f"api/code/run/{r.json()['run_id']}/").json()
    assert res["status"] == "done" and res["total"] == 1 and res["cases"][0]["expected"] == "3"
    with tenant_context(ns.client):
        assert not CodingSubmission.objects.exists() or not CodingSubmission.objects.filter(
            attempt=attempt_of(ns)).exists()  # runs are never stored


def test_run_limit(build, signin, runner, django_capture_on_commit_callbacks):
    ns, rr, q = _coding(build, signin, runner, "code2@example.com")
    for _ in range(10):
        with django_capture_on_commit_callbacks(execute=True):
            assert rr.post("api/code/run/", {"seq": 2, "language": "python", "source": "a"}).status_code == 202
    assert rr.post("api/code/run/", {"seq": 2, "language": "python", "source": "a"}).status_code == 429


def test_submit_scores_by_hidden_weight(build, signin, runner, django_capture_on_commit_callbacks, monkeypatch):
    ns, rr, q = _coding(build, signin, runner, "code3@example.com")
    real = judge0.run_cases

    def partial(language, source, cases, time_limit_ms, memory_mb):
        out = real(language, source, cases, time_limit_ms, memory_mb)
        for r, c in zip(out, cases, strict=False):  # only the weight-1 case passes
            if c.weight != 1:
                r.passed, r.status = False, "wrong_answer"
        return out

    monkeypatch.setattr(judge0, "run_cases", partial)
    body = {"seq": 2, "language": "python", "source": "print(4)", "idempotency_key": "k-1"}
    with django_capture_on_commit_callbacks(execute=True):
        r = rr.post("api/code/submit/", body)
    assert r.status_code == 202 and r.json()["submits_left"] == 4
    with tenant_context(ns.client):
        sub = CodingSubmission.objects.get(attempt=attempt_of(ns))
        assert sub.status == "graded" and sub.passed_cases == 1 and sub.total_cases == 2
        assert sub.points_earned == Decimal("2.50")  # 10 x 1 / (1 + 3)
        assert SubmissionTestResult.objects.filter(submission=sub).count() == 2
    # same idempotency key -> replay, no extra submit
    with django_capture_on_commit_callbacks(execute=True):
        r2 = rr.post("api/code/submit/", body)
    assert r2.json()["replayed"] and r2.json()["submits_left"] == 4
    s = rr.get("api/code/submission/?seq=2").json()["submission"]
    assert s == {**s, "status": "graded", "passed": 1, "total": 2}
    assert "input" not in str(s)


def test_compile_error_scores_zero_and_submit_limit(build, signin, runner, django_capture_on_commit_callbacks):
    ns, rr, q = _coding(build, signin, runner, "code4@example.com")
    for i in range(5):
        with django_capture_on_commit_callbacks(execute=True):
            r = rr.post("api/code/submit/", {"seq": 2, "language": "python", "source": "COMPILE_ERROR",
                                              "idempotency_key": f"k{i}"})
        assert r.status_code == 202
    r = rr.post("api/code/submit/", {"seq": 2, "language": "python", "source": "ok", "idempotency_key": "k9"})
    assert r.status_code == 429
    with tenant_context(ns.client):
        sub = CodingSubmission.objects.get(attempt=attempt_of(ns))
        assert sub.submit_count == 5 and sub.points_earned == 0 and sub.passed_cases == 0


def test_flush_drafts_on_submit(build, signin, runner, django_capture_on_commit_callbacks):
    ns, rr, q = _coding(build, signin, runner, "code5@example.com")
    rr.post("api/code/draft/", {"seq": 2, "language": "python", "source": "print(4)"})
    with django_capture_on_commit_callbacks() as callbacks:
        assert rr.post("api/submit/").status_code == 200
    with tenant_context(ns.client):  # in production these run at commit, inside the tenant context
        for cb in callbacks:
            cb()
    a = attempt_of(ns)
    with tenant_context(ns.client):
        sub = CodingSubmission.objects.get(attempt=a)
        assert sub.auto_submitted and sub.status == "graded" and sub.points_earned == Decimal("10.00")
        a.result.refresh_from_db()
        assert not a.result.coding_pending
    cache.clear()
