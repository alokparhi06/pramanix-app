"""ORG-05 report switch-off, DAT-02 retention, PRC-22 media retention, tenant outbox."""
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.org.models import OrgSettings


def _candidate(email="cand@x.test", name="Cand One"):
    from apps.candidates_global.models import Candidate

    return Candidate.objects.create(email=email, name=name)


def _org_candidate(owner, email="oc@x.test", **kw):
    from apps.hiring.models import OrgCandidate

    return OrgCandidate.objects.create(email=email, name=kw.pop("name", "Priya Sharma"), owner=owner, **kw)


def _attempt(owner, oc, *, started_at, submitted_at=None):
    from apps.assessments.models import Assessment, Invitation
    from apps.testing.models import Attempt

    a = Assessment.objects.create(title="Python test", created_by=owner)
    cand_id = oc.candidate_id or oc.pk
    inv = Invitation.objects.create(assessment=a, org_candidate=oc, candidate_id=cand_id, token_hash=str(oc.pk)[:60],
                                    expires_at=timezone.now() + timedelta(days=3), sent_by=owner)
    return Attempt.objects.create(invitation=inv, assessment=a, candidate_id=cand_id, started_at=started_at,
                                  deadline_at=started_at + timedelta(hours=1), submitted_at=submitted_at,
                                  status="submitted" if submitted_at else "in_progress")


# ------------------------------------------------------------------ ORG-05
def test_report_mode_off_disables_shares_and_index(admin_client, tenant, other_tenant, django_capture_on_commit_callbacks):
    from apps.candidates_global.models import CandidateInvitationIndex
    from apps.sharing.models import ReportShare

    cand = _candidate()
    import uuid

    mine = ReportShare.objects.create(public_id="pub-mine", candidate=cand, client=tenant, invitation_id=uuid.uuid4(),
                                      verification_id="V1")
    theirs = ReportShare.objects.create(public_id="pub-theirs", candidate=cand, client=other_tenant,
                                        invitation_id=uuid.uuid4(), verification_id="V2")
    exp = timezone.now() + timedelta(days=1)
    idx = CandidateInvitationIndex.objects.create(candidate=cand, client=tenant, invitation_id=mine.invitation_id,
                                                  org_name="Acme", assessment_title="T", expires_at=exp,
                                                  report_allowed=True, report_mode="band")
    other_idx = CandidateInvitationIndex.objects.create(candidate=cand, client=other_tenant,
                                                        invitation_id=theirs.invitation_id, org_name="Beta",
                                                        assessment_title="T", expires_at=exp, report_allowed=True,
                                                        report_mode="band")
    assert admin_client.get("/settings/visibility/").context["share_count"] == 1
    with django_capture_on_commit_callbacks(execute=True):
        r = admin_client.post("/settings/visibility/", {"hr_sees_all_candidates": "on", "report_mode": "off"})
    assert r.status_code == 302
    mine.refresh_from_db(); theirs.refresh_from_db(); idx.refresh_from_db(); other_idx.refresh_from_db()  # noqa: E702
    assert mine.enabled is False and mine.revoked_reason == "org_disabled" and mine.revoked_at
    assert theirs.enabled is True  # other tenant untouched
    assert idx.report_allowed is False and idx.report_mode == "off"
    assert other_idx.report_allowed is True
    assert OrgSettings.get_solo().report_mode == "off"
    # candidate emailed through the tenant outbox
    from apps.audit.models import Outbox

    row = Outbox.objects.get(event_type="email")
    assert row.payload["to"] == cand.email and row.payload["template"] == "share_disabled"
    assert row.processed_at is not None
    assert any(cand.email in m.to for m in mail.outbox)


def test_report_mode_band_to_score_updates_index(admin_client, tenant):
    import uuid

    from apps.candidates_global.models import CandidateInvitationIndex

    cand = _candidate()
    idx = CandidateInvitationIndex.objects.create(candidate=cand, client=tenant, invitation_id=uuid.uuid4(),
                                                  org_name="Acme", assessment_title="T",
                                                  expires_at=timezone.now(), report_allowed=True, report_mode="band")
    admin_client.post("/settings/visibility/", {"hr_sees_all_candidates": "on", "report_mode": "score_band"})
    idx.refresh_from_db()
    assert idx.report_mode == "score_band" and idx.report_allowed


# ------------------------------------------------------------------ DAT-02
def test_retention_anonymises_old_candidates(admin_user, media_root, tenant):
    from apps.core.storage import TenantStorage
    from apps.hiring.models import OrgCandidate
    from apps.org import services
    from apps.org.tasks import retention_for_schema

    storage = TenantStorage()
    storage.save("resumes/old.pdf", b"%PDF-1.4 old")
    old = _org_candidate(admin_user, email="old@x.test", phone="99999", resume_text="secret cv",
                         resume_path="resumes/old.pdf", parsed={"summary": "x"})
    fresh = _org_candidate(admin_user, email="fresh@x.test")
    OrgCandidate.objects.filter(pk=old.pk).update(updated_at=timezone.now() - timedelta(days=200))
    assert services.retention_due_count(180) == 1

    result = retention_for_schema(tenant.schema_name, weekday=2)
    assert result["anonymised"] == 1
    old.refresh_from_db(); fresh.refresh_from_db()  # noqa: E702
    assert old.name == "Anonymised candidate" and old.email == f"anon+{old.pk}@invalid"
    assert old.phone == "" and old.resume_text == "" and old.parsed == {} and old.resume_path == ""
    assert old.anonymised_at is not None
    assert not storage.exists("resumes/old.pdf")
    assert fresh.anonymised_at is None and fresh.name == "Priya Sharma"
    assert services.retention_due_count(180) == 0


def test_retention_respects_recent_application_activity(admin_user, tenant):
    from apps.hiring.models import Application, JobDescription, OrgCandidate
    from apps.org import services

    oc = _org_candidate(admin_user)
    jd = JobDescription.objects.create(title="Dev", description_text="x", owner=admin_user)
    Application.objects.create(jd=jd, org_candidate=oc, owner=admin_user)
    OrgCandidate.objects.filter(pk=oc.pk).update(updated_at=timezone.now() - timedelta(days=400))
    assert services.retention_due_count(180) == 0  # application touched recently


def test_media_retention_deletes_snapshots(admin_user, media_root, tenant):
    from apps.core.storage import TenantStorage
    from apps.org.tasks import retention_for_schema
    from apps.testing.models import Attempt, ProctoringEvent

    storage = TenantStorage()
    oc = _org_candidate(admin_user)
    long_ago = timezone.now() - timedelta(days=45)
    old = _attempt(admin_user, oc, started_at=long_ago, submitted_at=long_ago + timedelta(minutes=30))
    storage.save("proctoring/ref.jpg", b"jpg")
    storage.save("proctoring/snap1.jpg", b"jpg")
    Attempt.objects.filter(pk=old.pk).update(reference_photo_path="proctoring/ref.jpg")
    ProctoringEvent.objects.create(attempt=old, type="no_face", snapshot_path="proctoring/snap1.jpg")

    oc2 = _org_candidate(admin_user, email="new@x.test")
    recent = _attempt(admin_user, oc2, started_at=timezone.now() - timedelta(days=2))
    storage.save("proctoring/snap2.jpg", b"jpg")
    ProctoringEvent.objects.create(attempt=recent, type="no_face", snapshot_path="proctoring/snap2.jpg")

    mail.outbox.clear()
    result = retention_for_schema(tenant.schema_name, weekday=0)  # Monday -> digest
    assert result["media_attempts"] == 1
    old.refresh_from_db()
    assert old.media_deleted_at and old.reference_photo_path == ""
    assert ProctoringEvent.objects.get(attempt=old).snapshot_path == ""
    assert not storage.exists("proctoring/ref.jpg") and not storage.exists("proctoring/snap1.jpg")
    assert storage.exists("proctoring/snap2.jpg")
    assert result["digest_emails"] == 1
    assert any(admin_user.email in m.to for m in mail.outbox)


def test_retention_all_runs_every_active_tenant(db, monkeypatch):
    from apps.org import tasks

    seen = []
    monkeypatch.setattr(tasks, "retention_for_schema", lambda s: seen.append(s) or {})
    tasks.retention_all()
    assert {"t_acme", "t_beta"} <= set(seen)


# ------------------------------------------------------------------ outbox
def test_outbox_retries_and_records_error(tenant, monkeypatch):
    from apps.audit import tasks
    from apps.audit.models import Outbox

    row = Outbox.objects.create(event_type="email", payload={"to": "a@b.test", "subject": "S",
                                                              "template": "share_disabled", "context": {}})
    monkeypatch.setattr("apps.core.emails.send_email", lambda *a, **k: False)
    stats = tasks.process_outbox()
    row.refresh_from_db()
    assert stats["failed"] == 1 and row.attempts == 1 and row.processed_at is None and row.last_error
    # backoff: an immediate second run skips it
    assert tasks.process_outbox()["skipped"] == 1
    Outbox.objects.filter(pk=row.pk).update(updated_at=timezone.now() - timedelta(hours=1))
    monkeypatch.setattr("apps.core.emails.send_email", lambda *a, **k: True)
    assert tasks.process_outbox()["sent"] == 1
    row.refresh_from_db()
    assert row.processed_at is not None and row.last_error == ""


@pytest.mark.parametrize("n", [1])
def test_outbox_flush_all(tenant, n):
    from apps.audit.models import Outbox
    from apps.audit.tasks import flush_tenant_outbox_all

    Outbox.objects.create(event_type="email", payload={"to": "x@y.test", "subject": "Hi", "template": "share_disabled",
                                                        "context": {"org_name": "Acme"}})
    out = flush_tenant_outbox_all()
    assert out.get(tenant.schema_name, {}).get("sent") == n
