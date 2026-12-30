"""AI jobs, Celery dispatch, JD/resume services and the job status partial (incl. cross-tenant)."""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.ai import services
from apps.ai.jobs import start_job
from apps.ai.models import AiJob
from apps.ai.provider import AiError
from apps.ai.tasks import execute_job

pytestmark = pytest.mark.django_db


def test_extract_jd_and_parse_resume(catalog, jd, org_candidate):
    services.extract_jd(jd)
    jd.refresh_from_db()
    skills = {s.skill_name: s for s in jd.skills.all()}
    assert {"Python", "Django", "PostgreSQL", "REST APIs"} <= set(skills)
    assert skills["Python"].importance == "core" and skills["Python"].expected_years == 3
    assert skills["Docker"].importance == "nice" and skills["AWS"].importance == "nice"
    assert jd.extraction_status == "done" and jd.seniority == "mid" and len(jd.embedding) == 256

    from apps.hiring.models import CandidateSkill

    CandidateSkill.objects.create(org_candidate=org_candidate, skill_name="Python", years=9, source="hr")
    services.parse_resume(org_candidate)
    oc = org_candidate
    oc.refresh_from_db()
    assert oc.parse_status == "parsed" and float(oc.total_experience_years) == 5.0
    assert oc.phone and oc.location == "Pune, India" and oc.current_title
    names = {s.skill_name: s for s in oc.skills.all()}
    assert names["Python"].source == "hr" and float(names["Python"].years) == 9  # HR edit kept
    assert {"Django", "PostgreSQL", "Docker", "JavaScript"} <= set(names)
    assert oc.parsed["roles"] and {"title", "company", "from", "to"} <= set(oc.parsed["roles"][0])
    assert oc.parsed["certifications"] and oc.parsed["education"]


def test_parse_failure_marks_candidate(tenant, org_candidate, monkeypatch):
    def boom(*a, **k):
        raise AiError("down")

    monkeypatch.setattr(services, "complete_json", boom)
    with pytest.raises(AiError):
        services.parse_resume(org_candidate)
    org_candidate.refresh_from_db()
    assert org_candidate.parse_status == "failed" and org_candidate.parse_error


def test_start_job_runs_on_commit_and_copies_redirect(catalog, application, hr_user,
                                                      django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        job = start_job("jd_extract", application.jd, params={"redirect": "/hiring/jds/x/"}, user=hr_user)
    job.refresh_from_db()
    assert job.status == "done" and job.progress == 100
    assert job.result["redirect"] == "/hiring/jds/x/" and job.result["matches"] == 1
    application.refresh_from_db()
    assert application.match_score is not None


def test_resume_job_and_generate_job(catalog, application, make_assessment, hr_user):
    job = start_job("resume_parse", application.org_candidate, user=hr_user)
    execute_job(job.pk)
    job.refresh_from_db()
    assert job.status == "done"
    a = make_assessment()
    job = start_job("generate_paper", a, user=hr_user)
    a.refresh_from_db()
    assert a.status == "generating"
    execute_job(job.pk)
    job.refresh_from_db()
    a.refresh_from_db()
    assert job.status == "done" and job.result["items"] == 6 and a.status == "review"


def test_failed_job_and_retry(catalog, make_assessment, hr_user, staff_client, monkeypatch,
                              django_capture_on_commit_callbacks):
    a = make_assessment()
    job = start_job("generate_paper", a, user=hr_user)
    real = services.complete_json

    def boom(*args, **kw):
        raise AiError("The AI service could not complete the request.")

    monkeypatch.setattr(services, "complete_json", boom)
    execute_job(job.pk)
    job.refresh_from_db()
    assert job.status == "failed" and "could not complete" in job.error

    client = staff_client(hr_user)
    url = reverse("ai:job_status", args=[job.pk])
    html = client.get(url, HTTP_HX_REQUEST="true").content.decode()
    assert "Retry" in html and reverse("ai:job_retry", args=[job.pk]) in html

    monkeypatch.setattr(services, "complete_json", real)
    with django_capture_on_commit_callbacks(execute=True):
        resp = client.post(reverse("ai:job_retry", args=[job.pk]), HTTP_HX_REQUEST="true")
    assert resp.status_code == 200
    job.refresh_from_db()
    assert job.status == "done"
    from apps.audit.models import AuditLog

    assert AuditLog.objects.filter(action="ai.job_retry").exists()


def test_job_status_partial_polling_and_redirect(tenant, hr_user, staff_client):
    job = AiJob.objects.create(kind="jd_extract", status="running", progress=40, params={"redirect": "/next/"})
    client = staff_client(hr_user)
    url = reverse("ai:job_status", args=[job.pk])
    html = client.get(url, HTTP_HX_REQUEST="true").content.decode()
    assert 'hx-trigger="every 1.5s"' in html and "progress" in html and "ai-glow" in html
    job.status, job.result = "done", {"redirect": "/next/"}
    job.save()
    resp = client.get(url + "?from=running", HTTP_HX_REQUEST="true")
    assert resp["HX-Redirect"] == "/next/"
    resp = client.get(url, HTTP_HX_REQUEST="true")  # embedded finished job: no redirect loop
    assert "HX-Redirect" not in resp and "every 1.5s" not in resp.content.decode()


def test_job_status_requires_login_and_tenant_isolation(tenant, other_tenant, hr_user, anon_tenant_client,
                                                        staff_client, make_user):
    from django_tenants.utils import schema_context

    job = AiJob.objects.create(kind="jd_extract")
    url = reverse("ai:job_status", args=[job.pk])
    assert anon_tenant_client.get(url).status_code == 302
    with schema_context(other_tenant.schema_name):
        beta_user = make_user("hr@beta.test", "Beta HR", "hr")
        resp = staff_client(beta_user, slug="beta").get(url)
    assert resp.status_code == 404
