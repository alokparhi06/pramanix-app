"""INV-01..04 and the CONTRACTS §4 invitation interface; expiry and reminder tasks."""
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from apps.assessments import invitations
from apps.assessments.models import Invitation, InvitationStatus
from apps.assessments.services import AssessmentError
from apps.assessments.tasks import expire_invitations, expire_invitations_all, send_reminders
from apps.candidates_global.models import Candidate, CandidateInvitationIndex
from apps.core.security import decrypt, hash_token

from .conftest import make_paper


def _paper_for(app, user):
    from apps.assessments import services

    a = make_paper(user, purpose="jd_based", application=app, jd=app.jd, org_candidate=app.org_candidate)
    services.approve(a, user)
    a.refresh_from_db()
    return a


def test_send_invitation_contract(admin_user, application):
    a = _paper_for(application, admin_user)
    oc = application.org_candidate
    inv, link = invitations.send_invitation(a, oc, sent_by=admin_user, validity_hours=48, message="Good luck",
                                            application=application)
    raw = link.rstrip("/").rsplit("/", 1)[-1]
    assert "/t/acme/" in link
    # token: hash stored, raw never stored in clear
    assert inv.token_hash == hash_token(raw) and raw not in inv.token_hash and raw not in inv.token_enc
    assert decrypt(inv.token_enc) == raw
    assert invitations.find_by_token(raw) == inv and invitations.find_by_token("nope") is None
    # public candidate by email
    cand = Candidate.objects.get(email="asha.rao@example.com")
    oc.refresh_from_db()
    assert oc.candidate_id == cand.pk == inv.candidate_id
    # index row
    idx = CandidateInvitationIndex.objects.get(invitation_id=inv.pk)
    assert idx.candidate_id == cand.pk and idx.status == "pending" and idx.role_title == "Backend Engineer"
    assert idx.question_count == 5 and idx.duration_min == a.duration_min and idx.report_allowed
    assert abs((inv.expires_at - timezone.now()) - timedelta(hours=48)) < timedelta(minutes=1)
    # side effects
    application.refresh_from_db()
    assert application.status == "assessment_sent"
    a.proctoring.refresh_from_db()
    assert a.proctoring.frozen_at is not None
    assert len(mail.outbox) == 1 and link in mail.outbox[0].alternatives[0][0]
    assert "Good luck" in mail.outbox[0].body and inv.email_sent


def test_send_rules(admin_user, org_candidate):
    from apps.assessments.models import AssessmentStatus

    draft = make_paper(admin_user, status=AssessmentStatus.REVIEW)
    with pytest.raises(AssessmentError):
        invitations.send_invitation(draft, org_candidate, sent_by=admin_user, validity_hours=72)
    from apps.assessments import services

    services.approve(draft, admin_user)
    draft.refresh_from_db()
    for bad in (23, 337):
        with pytest.raises(AssessmentError):
            invitations.send_invitation(draft, org_candidate, sent_by=admin_user, validity_hours=bad)
    assert not Invitation.objects.exists()


def test_send_view_and_existing_public_candidate(staff_client, admin_user, org_candidate, approved_paper):
    Candidate.objects.create(email="asha.rao@example.com")
    c = staff_client(admin_user)
    r = c.post(f"/assessments/{approved_paper.pk}/send/", {"candidates": [str(org_candidate.pk)],
                                                            "validity_hours": "72", "message": ""})
    assert r.status_code == 200 and b"Copy link" in r.content
    assert Candidate.objects.filter(email="asha.rao@example.com").count() == 1
    assert Invitation.objects.count() == 1
    # a second send while the link is open is refused (re-issue instead)
    c.post(f"/assessments/{approved_paper.pk}/send/", {"candidates": [str(org_candidate.pk)], "validity_hours": "72"})
    assert Invitation.objects.count() == 1
    r = c.post(f"/assessments/{approved_paper.pk}/send/", {"candidates": [str(org_candidate.pk)],
                                                            "validity_hours": "500"})
    assert Invitation.objects.count() == 1


def test_reissue_supersedes(staff_client, admin_user, org_candidate, approved_paper):
    inv, _link = invitations.send_invitation(approved_paper, org_candidate, sent_by=admin_user, validity_hours=72)
    with pytest.raises(AssessmentError):
        invitations.reissue(inv, reason="  ", by=admin_user)
    c = staff_client(admin_user)
    assert c.get(f"/assessments/invitations/{inv.pk}/reissue/").status_code == 200
    r = c.post(f"/assessments/invitations/{inv.pk}/reissue/", {"reason": "Network failure"})
    assert r.status_code == 302
    inv.refresh_from_db()
    new = Invitation.objects.get(reissue_of=inv)
    assert inv.status == InvitationStatus.SUPERSEDED and inv.superseded_by == new
    assert new.status == InvitationStatus.PENDING and new.reissue_reason == "Network failure"
    assert new.token_hash != inv.token_hash
    assert CandidateInvitationIndex.objects.get(invitation_id=inv.pk).status == "superseded"
    assert CandidateInvitationIndex.objects.get(invitation_id=new.pk).status == "pending"
    with pytest.raises(AssessmentError):
        invitations.reissue(inv, reason="again", by=admin_user)
    assert mail.outbox[-1].to == [org_candidate.email]


def test_reissue_finalizes_open_attempt(monkeypatch, admin_user, org_candidate, approved_paper):
    inv, _ = invitations.send_invitation(approved_paper, org_candidate, sent_by=admin_user, validity_hours=72)
    calls = []

    class FakeAttempt:
        status, started_at, submitted_at, pk = "in_progress", None, None, "x"

    monkeypatch.setattr(invitations, "_attempt", lambda i: FakeAttempt() if i.pk == inv.pk else None)
    import apps.testing.services.scoring as scoring

    monkeypatch.setattr(scoring, "finalize_attempt", lambda attempt, reason: calls.append(reason))
    invitations.reissue(inv, reason="Candidate asked", by=admin_user)
    assert calls == ["superseded"]


def test_expiry_task(admin_user, org_candidate, approved_paper):
    inv, _ = invitations.send_invitation(approved_paper, org_candidate, sent_by=admin_user, validity_hours=24)
    Invitation.objects.filter(pk=inv.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert expire_invitations(connection.schema_name) == 1
    inv.refresh_from_db()
    assert inv.status == InvitationStatus.EXPIRED
    assert CandidateInvitationIndex.objects.get(invitation_id=inv.pk).status == "expired"
    assert expire_invitations(connection.schema_name) == 0
    assert isinstance(expire_invitations_all(), dict)


def test_reminder_task(admin_user, org_candidate, approved_paper):
    soon, _ = invitations.send_invitation(approved_paper, org_candidate, sent_by=admin_user, validity_hours=24)
    Invitation.objects.filter(pk=soon.pk).update(expires_at=timezone.now() + timedelta(hours=10))
    mail.outbox.clear()
    assert send_reminders(connection.schema_name) == 1
    soon.refresh_from_db()
    assert soon.reminder_sent_at is not None and len(mail.outbox) == 1
    assert "Reminder" in mail.outbox[0].subject
    assert send_reminders(connection.schema_name) == 0  # only once
    Invitation.objects.filter(pk=soon.pk).update(reminder_sent_at=None, expires_at=timezone.now() + timedelta(hours=60))
    assert send_reminders(connection.schema_name) == 0  # not within 24h
