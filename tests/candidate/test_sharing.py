"""S54 report + share link (SHR-01/02), S55 verify page (SHR-03), account deletion (SHR-04)."""
from django_tenants.utils import tenant_context

from apps.candidates_global.models import Candidate, CandidateInvitationIndex, CandidateSession
from apps.hiring.models import OrgCandidate
from apps.sharing.models import ReportShare
from apps.testing.models import Attempt

from .conftest import attempt_of


def _finish(ns, c, runner):
    rr = runner(c, ns.base)
    rr.start()
    rr.handshake()
    oid = rr.post("api/goto/", {"seq": 1}).json()["question"]["options"][0]["id"]
    rr.post("api/answer/", {"seq": 1, "selected": [oid]})
    rr.post("api/submit/")
    return attempt_of(ns)


def test_report_share_verify_revoke(build, signin, runner, public_client):
    ns = build(email="share@example.com")
    c = signin(ns.cand)
    a = _finish(ns, c, runner)
    report = f"/v/my/{ns.slug}/{ns.inv.pk}/"
    html = c.get(report).content.decode()
    with tenant_context(ns.client):
        vid = Attempt.objects.get(pk=a.pk).result.verification_id
    assert vid in html and "Python" in html and "Option 0" not in html and "integrity" not in html.lower()
    assert "View report" in c.get("/candidate/").content.decode()
    c.post(report + "share/")
    share = ReportShare.objects.get(invitation_id=ns.inv.pk)
    assert len(share.public_id) == 12 and share.snapshot["verification_id"] == vid
    assert "integrity" not in str(share.snapshot) and "answers" not in str(share.snapshot)
    html = c.get(report).content.decode()
    assert "linkedin.com/sharing/share-offsite/?url=" in html and share.public_id in html
    # public page: no sign-in, noindex, counts views, OG tags
    r = public_client.get(f"/v/{share.public_id}/")
    assert r.status_code == 200 and r["X-Robots-Tag"].startswith("noindex")
    body = r.content.decode()
    assert 'name="robots" content="noindex' in body and "og:title" in body and vid in body
    share.refresh_from_db()
    assert share.view_count == 1
    img = public_client.get(f"/v/{share.public_id}/og.png")
    assert img.status_code == 200 and img["Content-Type"] == "image/png"
    # revoke
    c.post(report + "revoke/")
    r = public_client.get(f"/v/{share.public_id}/")
    assert r.status_code == 410 and b"no longer active" in r.content
    assert public_client.get(f"/v/{share.public_id}/og.png").status_code == 404
    assert public_client.get("/v/doesnotexist/").status_code == 404


def test_report_hidden_when_org_mode_off(build, signin, runner):
    from apps.org.models import OrgSettings

    ns = build(email="off@example.com")
    c = signin(ns.cand)
    _finish(ns, c, runner)
    with tenant_context(ns.client):
        s = OrgSettings.get_solo()
        s.report_mode = "off"
        s.save()
    try:
        r = c.get(f"/v/my/{ns.slug}/{ns.inv.pk}/")
        assert b"Report not available" in r.content
        c.post(f"/v/my/{ns.slug}/{ns.inv.pk}/share/")
        assert not ReportShare.objects.filter(invitation_id=ns.inv.pk).exists()
    finally:
        with tenant_context(ns.client):
            s.report_mode = "band"
            s.save()


def test_other_candidate_cannot_open_report(build, signin, runner):
    ns = build(email="mine@example.com")
    _finish(ns, signin(ns.cand), runner)
    other = build(email="notmine@example.com")
    assert signin(other.cand).get(f"/v/my/{ns.slug}/{ns.inv.pk}/").status_code == 404


def test_account_deletion_anonymises_both_tenants(build, signin, runner):
    a = build("acme", "gone@example.com")
    b = build("beta", "gone@example.com")
    c = signin(a.cand)
    _finish(a, c, runner)
    c.post(f"/v/my/acme/{a.inv.pk}/share/")
    share = ReportShare.objects.get(invitation_id=a.inv.pk)
    r = c.post("/candidate/account/delete/", {"confirm_email": "wrong@example.com"})
    assert Candidate.objects.get(pk=a.cand.pk).status == "active"
    r = c.post("/candidate/account/delete/", {"confirm_email": "gone@example.com"})
    assert r.status_code == 200
    cand = Candidate.objects.get(pk=a.cand.pk)
    # eager Celery: the removal job already ran (on_commit executes at the end of the test transaction is not
    # guaranteed), so run it explicitly as the daily job would
    from apps.candidates_global.services import process_deletions

    process_deletions()
    cand.refresh_from_db()
    assert cand.status == "deleted" and cand.email.endswith("@deleted.invalid") and not cand.name
    assert not CandidateSession.objects.filter(candidate=cand, revoked_at__isnull=True).exists()
    assert not CandidateInvitationIndex.objects.filter(candidate=cand).exists()
    share.refresh_from_db()
    assert not share.enabled and share.revoked_reason == "deleted" and share.snapshot == {}
    for ns in (a, b):
        with tenant_context(ns.client):
            oc = OrgCandidate.objects.get(pk=ns.oc.pk)
            assert oc.anonymised_at and oc.name == "Deleted candidate" and oc.resume_path == "" and oc.phone == ""
            assert "gone@" not in oc.email
    with tenant_context(a.client):
        assert Attempt.objects.get(invitation=a.inv).last_ip is None
    assert c.get("/candidate/").status_code == 302


def test_account_update(build, signin):
    ns = build(email="me@example.com")
    c = signin(ns.cand)
    r = c.post("/candidate/account/", {"name": "Cara C", "phone": "+44 20 1234", "preferred_language": "ar"})
    assert r.status_code == 302
    cand = Candidate.objects.get(pk=ns.cand.pk)
    assert cand.name == "Cara C" and cand.preferred_language == "ar"
    html = c.get("/candidate/account/").content.decode()
    assert 'dir="rtl"' in html and 'lang="ar"' in html
