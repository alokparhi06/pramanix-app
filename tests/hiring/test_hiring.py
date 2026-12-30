"""Hiring acceptance tests: JD-01..04, CAN-01..07, ORG-04 visibility, PRD 8.6/8.7, tenant isolation."""
from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django_tenants.utils import schema_context

from apps.audit.models import AuditLog
from apps.hiring import services
from apps.hiring.models import Application, JdStatus, JobDescription, OrgCandidate

from .conftest import make_docx, make_pdf

RESUME = "Cara Candidate\ncara@example.com\n+1 555 123 4567\nPython developer with Django"


# ------------------------------------------------------------------ JD
def test_jd_open_requires_skill_and_valid_range(ai, admin_user, make_jd):
    jd = make_jd(admin_user, skills=())
    with pytest.raises(services.HiringError):
        services.set_jd_status(jd, JdStatus.OPEN)
    services.add_jd_skill(jd, "Python")
    services.set_jd_status(jd, JdStatus.OPEN)
    jd.refresh_from_db()
    assert jd.status == "open" and jd.opened_at is not None
    assert AuditLog.objects.filter(action="jd.open", entity_id=str(jd.pk)).exists()


def test_jd_lifecycle_no_reopen_and_closed_rejects_candidates(ai, admin_user, make_jd, make_oc):
    jd = make_jd(admin_user, status="open")
    with pytest.raises(services.HiringError):
        services.set_jd_status(jd, JdStatus.DRAFT)
    services.set_jd_status(jd, JdStatus.CLOSED)
    with pytest.raises(services.HiringError):
        services.set_jd_status(jd, JdStatus.OPEN)
    with pytest.raises(services.HiringError):
        services.add_to_jd(make_oc(admin_user), jd, user=admin_user)


def test_jd_form_rejects_min_above_max(ai, admin_user, staff_client):
    c = staff_client(admin_user)
    r = c.post("/jds/new/", {"title": "X", "employment_type": "full_time", "experience_min": "6",
                             "experience_max": "2", "description_text": "Python"})
    assert r.status_code == 200
    assert not JobDescription.objects.filter(title="X").exists()


def test_jd_create_starts_extraction_job(ai, admin_user, staff_client):
    c = staff_client(admin_user)
    r = c.post("/jds/new/", {"title": "Data Eng", "employment_type": "full_time", "experience_min": "1",
                             "experience_max": "4", "description_text": "Spark and Python"})
    jd = JobDescription.objects.get(title="Data Eng")
    assert r.status_code == 302 and r["Location"] == f"/jds/{jd.pk}/"
    assert jd.extraction_status == "pending" and jd.owner == admin_user
    assert [j.kind for j in ai.jobs] == ["jd_extract"]


def test_jd_upload_txt_and_reject_image_only_pdf(ai, admin_user, staff_client):
    c = staff_client(admin_user)
    base = {"title": "Upload JD", "employment_type": "full_time", "experience_min": "0", "experience_max": "3"}
    r = c.post("/jds/new/", {**base, "source_file": SimpleUploadedFile(
        "jd.txt", b"We need Go and Kubernetes engineers for the platform team.")})
    assert r.status_code == 302, r.context["form"].errors
    jd = JobDescription.objects.get(title="Upload JD")
    assert "Kubernetes" in jd.description_text and jd.source_file_path.startswith("jds/")
    r = c.post("/jds/new/", {**base, "title": "Scan", "source_file": SimpleUploadedFile("scan.pdf", make_pdf(None))})
    assert r.status_code == 200 and not JobDescription.objects.filter(title="Scan").exists()


def test_duplicate_jd_copies_skills_as_draft(ai, admin_user, hr_user, make_jd, staff_client):
    jd = make_jd(admin_user, skills=("Python", "SQL"), status="open")
    r = staff_client(hr_user).post(f"/jds/{jd.pk}/duplicate/")
    copy = JobDescription.objects.exclude(pk=jd.pk).get()
    assert r.status_code == 302
    assert copy.status == "draft" and copy.owner == hr_user and copy.title.startswith(jd.title)
    assert sorted(s.skill_name for s in copy.skills.all()) == ["Python", "SQL"]


def test_jd_list_search_and_counts(ai, admin_user, make_jd, staff_client):
    make_jd(admin_user, title="Alpha Role", status="open")
    make_jd(admin_user, title="Beta Role")
    c = staff_client(admin_user)
    r = c.get("/jds/?q=alpha")
    assert r.status_code == 200 and b"Alpha Role" in r.content and b"Beta Role" not in r.content
    r = c.get("/jds/?status=draft", HTTP_HX_REQUEST="true")
    assert b"Beta Role" in r.content and b"Alpha Role" not in r.content


def test_jd_skill_editor_htmx(ai, admin_user, make_jd, staff_client):
    jd = make_jd(admin_user, skills=())
    c = staff_client(admin_user)
    r = c.post(f"/jds/{jd.pk}/skills/add/", {"name": "Python", "importance": "core"}, HTTP_HX_REQUEST="true")
    assert r.status_code == 200 and b"Python" in r.content
    skill = jd.skills.get()
    c.post(f"/jds/{jd.pk}/skills/{skill.pk}/", {"importance": "nice", "weight": "2", "expected_years": "3"},
           HTTP_HX_REQUEST="true")
    skill.refresh_from_db()
    assert skill.importance == "nice" and skill.weight == Decimal("2") and skill.expected_years == Decimal("3")
    r = c.post(f"/jds/{jd.pk}/skills/{skill.pk}/", {"weight": "99"}, HTTP_HX_REQUEST="true")
    assert b"between" in r.content
    c.post(f"/jds/{jd.pk}/skills/{skill.pk}/delete/", HTTP_HX_REQUEST="true")
    assert not jd.skills.exists()
    r = c.get("/jds/skills/suggest/?name=Py")
    assert b'value="Python"' in r.content


# ------------------------------------------------------------------ candidates
def test_add_candidate_dedupes_by_email(ai, hr_user, make_jd):
    jd1 = make_jd(hr_user, title="JD1", status="open")
    jd2 = make_jd(hr_user, title="JD2", status="open")
    r1 = services.add_candidate(name="Cara", email="Cara@Example.com", experience=Decimal("3"), jd=jd1, user=hr_user)
    r2 = services.add_candidate(name="Cara C", email="cara@example.com", jd=jd2, user=hr_user)
    assert not r1.reused and r2.reused
    assert OrgCandidate.objects.count() == 1
    assert Application.objects.filter(org_candidate=r1.org_candidate).count() == 2
    with pytest.raises(services.HiringError):
        services.add_candidate(name="Cara", email="cara@example.com", jd=jd1, user=hr_user)


def test_add_candidate_view_with_resume_parses_then_scans(ai, hr_user, make_jd, staff_client):
    jd = make_jd(hr_user, status="open")
    c = staff_client(hr_user)
    r = c.post(f"/jds/{jd.pk}/candidates/new/", {
        "name": "Cara", "email": "cara@example.com", "phone": "123",
        "resume": SimpleUploadedFile("cv.docx", make_docx(RESUME))})
    assert r.status_code == 302
    oc = OrgCandidate.objects.get()
    app = Application.objects.get()
    assert oc.resume_path == f"resumes/{oc.pk}/cv.docx" and "Python" in oc.resume_text
    assert oc.parse_status == "pending" and app.status == "added"
    assert [j.kind for j in ai.jobs] == ["resume_parse"]
    # parse job completes (simulated), page view finishes Added -> Scanned and scores
    from apps.ai.services import parse_resume

    parse_resume(oc)
    r = c.get(f"/candidates/{oc.pk}/")
    assert r.status_code == 200
    app.refresh_from_db()
    assert app.status == "scanned" and app.match_score is not None


def test_add_candidate_requires_experience_without_resume(ai, hr_user, staff_client):
    c = staff_client(hr_user)
    r = c.post("/candidates/new/", {"name": "No CV", "email": "nocv@example.com"})
    assert r.status_code == 200 and not OrgCandidate.objects.exists()
    r = c.post("/candidates/new/", {"name": "No CV", "email": "nocv@example.com", "experience": "2"})
    assert r.status_code == 302 and OrgCandidate.objects.get().total_experience_years == Decimal("2")


@pytest.mark.parametrize("name,data", [
    ("cv.png", b"\x89PNG...."),
    ("cv.txt", b"plain text resumes are not allowed"),
    ("big.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024 + 10)),
    ("scan.pdf", None),
])
def test_resume_file_validation(ai, hr_user, staff_client, name, data):
    data = make_pdf(None) if data is None else data
    r = staff_client(hr_user).post("/candidates/new/", {
        "name": "Bad", "email": "bad@example.com", "experience": "1", "resume": SimpleUploadedFile(name, data)})
    assert r.status_code == 200
    assert not OrgCandidate.objects.exists()


def test_validate_upload_rules():
    from django.core.exceptions import ValidationError

    assert services.validate_upload("a.PDF", 10, services.RESUME_EXTS) == ".pdf"
    for name, size in [("a.exe", 10), ("a.pdf", 5 * 1024 * 1024 + 1), ("a.docx", 0)]:
        with pytest.raises(ValidationError):
            services.validate_upload(name, size, services.RESUME_EXTS)


def test_editing_skills_recomputes_match(ai, hr_user, make_jd, make_oc, staff_client):
    jd = make_jd(hr_user, skills=("Python", "Go"), status="open")
    oc = make_oc(hr_user, total_experience_years=Decimal("3"))
    app = services.add_to_jd(oc, jd, user=hr_user)
    before = app.match_score
    c = staff_client(hr_user)
    r = c.post(f"/candidates/{oc.pk}/skills/add/", {"name": "Go", "years": "2"}, HTTP_HX_REQUEST="true")
    assert r.status_code == 200 and b'hx-swap-oob="true"' in r.content
    app.refresh_from_db()
    assert app.match_score > before and "go" in app.match_breakdown["matched"]
    skill = oc.skills.get()
    assert skill.source == "hr"
    c.post(f"/candidates/skills/{skill.pk}/delete/", HTTP_HX_REQUEST="true")
    app.refresh_from_db()
    assert app.match_score == before


# ------------------------------------------------------------------ status lifecycle (CAN-07, PRD 8.6)
def test_status_change_validated_and_audited(ai, hr_user, make_jd, make_oc, staff_client):
    jd = make_jd(hr_user, status="open")
    app = services.add_to_jd(make_oc(hr_user), jd, user=hr_user)
    with pytest.raises(services.HiringError):
        services.change_status(app, "in_progress")  # system-only status
    with pytest.raises(services.HiringError):
        services.change_status(app, "bogus")
    with pytest.raises(services.HiringError):
        services.change_status(app, "submitted", system=True)  # must pass through assessment_sent
    services.change_status(app, "assessment_sent", system=True)
    services.change_status(app, "submitted", system=True)
    with pytest.raises(services.HiringError):
        services.change_status(app, "added", system=True)  # no going back
    c = staff_client(hr_user)
    r = c.post(f"/candidates/applications/{app.pk}/status/", {"status": "shortlisted", "note": "Strong test"})
    assert r.status_code == 302
    app.refresh_from_db()
    assert app.status == "shortlisted" and app.status_note == "Strong test"
    log = AuditLog.objects.filter(action="application.status", entity_id=str(app.pk)).latest("created_at")
    assert log.detail == {"from": "submitted", "to": "shortlisted", "note": "Strong test"}
    services.change_status(app, "rejected")
    services.change_status(app, "shortlisted")


def test_bulk_shortlist_and_pipeline_sorting(ai, hr_user, make_jd, make_oc, staff_client):
    jd = make_jd(hr_user, status="open")
    a1 = services.add_to_jd(make_oc(hr_user, email="a@x.com", name="Ann"), jd, user=hr_user)
    a2 = services.add_to_jd(make_oc(hr_user, email="b@x.com", name="Bob"), jd, user=hr_user)
    Application.objects.filter(pk=a1.pk).update(match_score=30)
    Application.objects.filter(pk=a2.pk).update(match_score=90)
    c = staff_client(hr_user)
    r = c.get(f"/jds/{jd.pk}/")
    assert r.status_code == 200
    assert [a.pk for a in r.context["apps"]] == [a2.pk, a1.pk]
    r = c.get(f"/jds/{jd.pk}/?sort=score")
    assert [a.pk for a in r.context["apps"]] == [a1.pk, a2.pk]
    c.post(f"/jds/{jd.pk}/applications/bulk/", {"app": [a1.pk, a2.pk], "action": "shortlisted", "note": "ok"})
    assert set(Application.objects.values_list("status", flat=True)) == {"shortlisted"}
    r = c.get(f"/jds/{jd.pk}/?status=rejected")
    assert r.context["apps"] == []


# ------------------------------------------------------------------ visibility (ORG-04)
def test_hr_sees_only_own_candidates_when_setting_off(ai, hr_user, make_user, make_oc, staff_client):
    from apps.org.models import OrgSettings

    other = make_user("hr2@acme.test", "Other HR", "hr")
    mine = make_oc(hr_user, email="mine@x.com", name="Mine Person")
    theirs = make_oc(other, email="theirs@x.com", name="Theirs Person")
    c = staff_client(hr_user)
    r = c.get("/candidates/")
    assert b"Theirs Person" in r.content  # default: HR sees all
    s = OrgSettings.get_solo()
    s.hr_sees_all_candidates = False
    s.save()
    r = c.get("/candidates/")
    assert b"Mine Person" in r.content and b"Theirs Person" not in r.content
    assert c.get(f"/candidates/{theirs.pk}/").status_code == 404
    assert c.get(f"/candidates/{mine.pk}/").status_code == 200
    r = c.get("/candidates/?q=theirs")
    assert b"Theirs Person" not in r.content


def test_candidate_search_by_skill(ai, admin_user, make_oc, staff_client):
    from apps.hiring.models import CandidateSkill

    oc = make_oc(admin_user, name="Skilled One")
    make_oc(admin_user, email="z@x.com", name="Other One")
    CandidateSkill.objects.create(org_candidate=oc, skill_name="Rust")
    r = staff_client(admin_user).get("/candidates/?q=rust", HTTP_HX_REQUEST="true")
    assert b"Skilled One" in r.content and b"Other One" not in r.content


# ------------------------------------------------------------------ bulk upload (CAN-06)
def test_bulk_upload_limits():
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        services.stage_bulk_files([(f"{i}.pdf", b"x") for i in range(51)])
    with pytest.raises(ValidationError):
        services.stage_bulk_files([("a.zip", b"x"), ("b.pdf", b"x")])
    with pytest.raises(ValidationError):
        services.stage_bulk_files([("a.zip", b"not a zip")])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(51):
            zf.writestr(f"{i}.pdf", b"x")
    with pytest.raises(ValidationError):
        services.stage_bulk_files([("many.zip", buf.getvalue())])


def test_bulk_upload_end_to_end(ai, hr_user, make_jd, make_oc, staff_client):
    jd = make_jd(hr_user, status="open")
    existing = make_oc(hr_user, email="old@example.com", name="Old Timer", total_experience_years=Decimal("5"))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("cara.pdf", make_pdf("Cara Candidate cara@example.com Python developer with five years experience"))
        zf.writestr("old.docx", make_docx("Old Timer\nold@example.com\nPython"))
        zf.writestr("noemail.docx", make_docx("Someone\nno address here"))
        zf.writestr("scan.pdf", make_pdf(None))
        zf.writestr("notes.txt", b"not a resume, just some text notes in a plain file")
    c = staff_client(hr_user)
    r = c.post(f"/jds/{jd.pk}/bulk/", {"files": [SimpleUploadedFile("batch.zip", buf.getvalue())]})
    job = ai.jobs[-1]
    assert r.status_code == 302 and r["Location"] == f"/jds/{jd.pk}/bulk/{job.pk}/"
    assert job.kind == "bulk_upload" and len(job.params["files"]) == 5
    services.process_bulk_upload(job)
    job.refresh_from_db()
    by_name = {f["name"]: f for f in job.result["files"]}
    assert job.progress == 100
    assert by_name["cara.pdf"]["status"] == "added"
    assert by_name["old.docx"]["status"] == "reused"
    assert by_name["noemail.docx"]["status"] == "error"
    assert by_name["scan.pdf"]["status"] == "error"
    assert by_name["notes.txt"]["status"] == "error"
    assert OrgCandidate.objects.count() == 2
    cara = OrgCandidate.objects.get(email="cara@example.com")
    assert cara.parse_status == "parsed" and cara.resume_path.startswith(f"resumes/{cara.pk}/")
    assert Application.objects.filter(jd=jd).count() == 2
    assert Application.objects.get(jd=jd, org_candidate=cara).status == "scanned"
    assert Application.objects.get(jd=jd, org_candidate=existing).match_score is not None
    r = c.get(f"/jds/{jd.pk}/bulk/{job.pk}/")
    assert r.status_code == 200 and b"noemail.docx" in r.content


# ------------------------------------------------------------------ pages + tenant isolation
def test_pages_render(ai, admin_user, make_jd, make_oc, staff_client):
    jd = make_jd(admin_user, status="open")
    oc = make_oc(admin_user, parsed={"summary": "Hello", "education": ["BSc"]})
    services.add_to_jd(oc, jd, user=admin_user)
    c = staff_client(admin_user)
    for url in ["/jds/", "/jds/new/", f"/jds/{jd.pk}/", f"/jds/{jd.pk}/edit/", f"/jds/{jd.pk}/candidates/new/",
                f"/jds/{jd.pk}/bulk/", "/candidates/", "/candidates/new/", f"/candidates/{oc.pk}/",
                "/candidates/check-email/?email=cand@example.com"]:
        r = c.get(url)
        assert r.status_code == 200, url


def test_cross_tenant_jd_returns_404(ai, admin_user, other_tenant, make_jd, staff_client):
    from apps.accounts.models import User

    jd = make_jd(admin_user)
    oc = OrgCandidate.objects.create(email="x@y.com", name="X", owner=admin_user)
    with schema_context(other_tenant.schema_name):
        beta_admin = User(email="admin@beta.test", name="Beta Admin", role="org_admin")
        beta_admin.set_permanent_password("Passw0rd!x")
        beta_admin.save()
        c = staff_client(beta_admin, slug="beta")
        assert c.get(f"/jds/{jd.pk}/").status_code == 404
        assert c.get(f"/jds/{jd.pk}/edit/").status_code == 404
        assert c.post(f"/jds/{jd.pk}/status/", {"status": "open"}).status_code == 404
        assert c.get(f"/candidates/{oc.pk}/").status_code == 404
    assert JobDescription.objects.get(pk=jd.pk).status == "draft"


def test_anonymous_redirected(anon_tenant_client):
    r = anon_tenant_client.get("/jds/")
    assert r.status_code == 302 and "/accounts/login/" in r["Location"]
