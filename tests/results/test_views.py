"""Result screens: visibility (ORG-04), list filters, CSV export (RES-03), PDF (RES-02), actions, cross-tenant."""
from __future__ import annotations

import csv
import io

import pytest

from apps.testing.services.scoring import finalize_attempt


@pytest.fixture
def hr_only_own(tenant):
    from apps.org.models import OrgSettings

    org = OrgSettings.get_solo()
    org.hr_sees_all_candidates = False
    org.save()
    return org


@pytest.fixture
def two_results(paper_factory, hr_user, make_user):
    other_hr = make_user("hr2@acme.test", "Other HR", "hr")
    mine = paper_factory(hr_user, n_mcq=4, candidate_email="mine@x.test")
    mine.answer(0, [0])
    mine.answer(1, [0])
    mine.answer(2, [0])
    theirs = paper_factory(other_hr, n_mcq=4, candidate_email="theirs@x.test")
    theirs.answer(0, [1])
    finalize_attempt(mine.attempt, "manual")
    finalize_attempt(theirs.attempt, "manual")
    return mine, theirs, other_hr


def test_detail_renders(staff_client, hr_user, two_results):
    mine, _, _ = two_results
    r = staff_client(hr_user).get(f"/results/{mine.attempt.pk}/")
    assert r.status_code == 200
    body = r.content.decode()
    assert mine.candidate.name in body
    assert "Q0" in body and "PMX-" in body


def test_hr_cannot_open_other_hr_result_when_restricted(staff_client, hr_user, two_results, hr_only_own):
    mine, theirs, _ = two_results
    c = staff_client(hr_user)
    assert c.get(f"/results/{mine.attempt.pk}/").status_code == 200
    assert c.get(f"/results/{theirs.attempt.pk}/").status_code == 404
    assert c.get(f"/results/{theirs.attempt.pk}/pdf/").status_code == 404
    listing = c.get("/results/").content.decode()
    assert "mine@x.test" in listing and "theirs@x.test" not in listing


def test_hr_sees_all_when_org_allows(staff_client, hr_user, two_results):
    _, theirs, _ = two_results
    assert staff_client(hr_user).get(f"/results/{theirs.attempt.pk}/").status_code == 200


def test_admin_sees_all_even_when_restricted(staff_client, admin_user, two_results, hr_only_own):
    _, theirs, _ = two_results
    assert staff_client(admin_user).get(f"/results/{theirs.attempt.pk}/").status_code == 200


def test_list_filters_and_sort(staff_client, admin_user, two_results):
    c = staff_client(admin_user)
    body = c.get("/results/?band=strong").content.decode()
    assert "mine@x.test" not in body  # 75% -> good
    body = c.get("/results/?band=good").content.decode()
    assert "mine@x.test" in body and "theirs@x.test" not in body
    body = c.get("/results/?outcome=failed").content.decode()
    assert "theirs@x.test" in body and "mine@x.test" not in body
    body = c.get("/results/?q=theirs").content.decode()
    assert "theirs@x.test" in body and "mine@x.test" not in body
    body = c.get("/results/?sort=-score").content.decode()
    assert body.index("mine@x.test") < body.index("theirs@x.test")
    body = c.get("/results/?sort=score").content.decode()
    assert body.index("theirs@x.test") < body.index("mine@x.test")
    assert c.get("/results/?jd=not-a-uuid").status_code == 200
    assert c.get("/results/?from=2000-01-01&to=2100-01-01&integrity=high").status_code == 200


def _csv_rows(resp):
    text = b"".join(resp.streaming_content).decode("utf-8-sig") if resp.streaming else resp.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))


def test_csv_export_respects_visibility(staff_client, hr_user, admin_user, two_results, hr_only_own):
    from apps.audit.models import AuditLog

    rows = _csv_rows(staff_client(admin_user).get("/results/export.csv"))
    assert len(rows) == 3 and {r[1] for r in rows[1:]} == {"mine@x.test", "theirs@x.test"}
    rows = _csv_rows(staff_client(hr_user).get("/results/export.csv"))
    assert len(rows) == 2 and rows[1][1] == "mine@x.test"
    assert rows[1][5] == "75.00"
    assert AuditLog.objects.filter(action="results.export").count() == 2


def test_csv_injection_guard(staff_client, admin_user, paper_factory):
    p = paper_factory(admin_user, n_mcq=1, candidate_email="evil@x.test")
    p.candidate.name = "=HYPERLINK(1)"
    p.candidate.save()
    finalize_attempt(p.attempt, "manual")
    rows = _csv_rows(staff_client(admin_user).get("/results/export.csv"))
    assert rows[1][0] == "'=HYPERLINK(1)"


def test_pdf_generated_and_reused(staff_client, admin_user, two_results):
    from apps.core.storage import TenantStorage
    from apps.testing.models import Result

    mine, _, _ = two_results
    c = staff_client(admin_user)
    r = c.get(f"/results/{mine.attempt.pk}/pdf/")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf"
    assert r.content[:4] == b"%PDF" and len(r.content) > 1000
    res = Result.objects.get(attempt=mine.attempt)
    assert res.pdf_path == f"reports/{mine.attempt.pk}.pdf" and TenantStorage().exists(res.pdf_path)
    first_at = res.pdf_generated_at
    c.get(f"/results/{mine.attempt.pk}/pdf/")
    res.refresh_from_db()
    assert res.pdf_generated_at == first_at  # same file
    c.post(f"/results/{mine.attempt.pk}/recommendation/", {"recommendation": "Strong hire"})
    c.get(f"/results/{mine.attempt.pk}/pdf/")
    res.refresh_from_db()
    assert res.pdf_generated_at > first_at  # recommendation changed -> regenerated
    TenantStorage().delete(res.pdf_path)


def test_recommendation_and_status_actions_audited(staff_client, hr_user, two_results):
    from apps.audit.models import AuditLog
    from apps.testing.models import Result

    mine, _, _ = two_results
    c = staff_client(hr_user)
    c.post(f"/results/{mine.attempt.pk}/recommendation/", {"recommendation": "Good fundamentals"})
    res = Result.objects.get(attempt=mine.attempt)
    assert res.recommendation == "Good fundamentals" and res.recommended_by == hr_user
    c.post(f"/results/{mine.attempt.pk}/status/", {"action": "shortlist", "note": "Next round"})
    mine.application.refresh_from_db()
    assert mine.application.status == "shortlisted" and mine.application.status_note == "Next round"
    c.post(f"/results/{mine.attempt.pk}/status/", {"action": "reject"})
    mine.application.refresh_from_db()
    assert mine.application.status == "rejected"
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"results.recommend", "results.shortlist", "results.reject"} <= actions
    assert c.get(f"/results/{mine.attempt.pk}/status/").status_code == 405


def test_snapshot_view_is_audited_and_signed(staff_client, admin_user, two_results):
    from apps.audit.models import AuditLog
    from apps.testing.models import ProctoringEvent

    mine, _, _ = two_results
    ev = ProctoringEvent.objects.create(attempt=mine.attempt, type="no_face", severity="high",
                                        snapshot_path=f"proctoring/{mine.attempt.pk}/1.jpg")
    r = staff_client(admin_user).get(f"/results/{mine.attempt.pk}/snapshots/{ev.pk}/")
    assert r.status_code == 302 and "/media/s/" in r["Location"]
    assert AuditLog.objects.filter(action="results.snapshot_view", entity_id=str(ev.pk)).exists()


def test_low_integrity_suggests_reissue(staff_client, admin_user, paper_factory):
    from datetime import timedelta

    from django.utils import timezone

    from apps.testing.models import ProctoringEvent

    p = paper_factory(admin_user, n_mcq=1)
    for i in range(3):
        e = ProctoringEvent.objects.create(attempt=p.attempt, type="session_replaced", severity="high")
        ProctoringEvent.objects.filter(pk=e.pk).update(server_ts=timezone.now() + timedelta(minutes=i))
    finalize_attempt(p.attempt, "manual")
    body = staff_client(admin_user).get(f"/results/{p.attempt.pk}/").content.decode()
    assert f"/assessments/invitations/{p.invitation.pk}/reissue/" in body


def test_coding_section_and_regrade(staff_client, admin_user, paper_factory, monkeypatch):
    from apps.audit.models import AuditLog

    p = paper_factory(admin_user, n_mcq=1, coding=1)
    sub = p.submit_code(1, status="error")
    finalize_attempt(p.attempt, "manual")
    c = staff_client(admin_user)
    body = c.get(f"/results/{p.attempt.pk}/").content.decode()
    assert "highlight.js/11.10.0" in body and "print(1)" in body
    r = c.post(f"/results/{p.attempt.pk}/regrade/{sub.pk}/")
    assert r.status_code == 302
    sub.refresh_from_db()
    assert sub.status == "pending_regrade"
    assert AuditLog.objects.filter(action="results.regrade").exists()


def test_cross_tenant_404(staff_client, admin_user, two_results, other_tenant):
    from django_tenants.utils import schema_context

    from apps.accounts.models import User

    mine, _, _ = two_results
    with schema_context(other_tenant.schema_name):
        beta_admin = User(email="admin@beta.test", name="Beta Admin", role="org_admin")
        beta_admin.set_permanent_password("Passw0rd!x")
        beta_admin.save()
        c = staff_client(beta_admin, slug=other_tenant.slug)
    assert c.get(f"/results/{mine.attempt.pk}/").status_code == 404
    assert c.get(f"/results/{mine.attempt.pk}/pdf/").status_code == 404
    rows = _csv_rows(c.get("/results/export.csv"))
    assert len(rows) == 1


def test_anonymous_redirected(anon_tenant_client, two_results):
    mine, _, _ = two_results
    r = anon_tenant_client.get(f"/results/{mine.attempt.pk}/")
    assert r.status_code == 302 and "/accounts/login/" in r["Location"]


def test_dashboard_stats_visibility(hr_user, admin_user, two_results, hr_only_own):
    from apps.testing.services.stats import dashboard_stats

    s = dashboard_stats(admin_user)
    assert s["submitted_total"] == 2 and s["submitted_this_month"] == 2
    assert s["sent_this_month"] == 2 and s["pass_rate"] == 50.0
    assert s["avg_score"] == 37.5
    assert s["integrity"]["high"] == 2 and len(s["recent_results"]) == 2
    assert s["pipeline"]["submitted"] == 2
    h = dashboard_stats(hr_user)
    assert h["submitted_total"] == 1 and h["recent_results"][0]["candidate_email"] == "mine@x.test"
    assert h["pipeline"]["submitted"] == 1 and h["sent_this_month"] == 1
