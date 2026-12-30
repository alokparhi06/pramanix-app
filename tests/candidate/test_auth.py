"""ACC-07 candidate OTP sign-in, sessions, home (TST-01)."""
from datetime import timedelta

from django.conf import settings
from django.core import mail
from django.test import Client as HttpClient
from django.utils import timezone

from apps.candidates_global.models import CandidateOtp, CandidateSession

from .conftest import otp_from_mail


def _ask(c, email):
    return c.post("/candidate/login/", {"email": email})


def test_code_only_sent_when_invited_and_response_identical(build, public_client):
    build(email="invited@example.com")
    r1 = _ask(public_client, "invited@example.com")
    other = HttpClient(HTTP_HOST="localhost")
    r2 = _ask(other, "stranger@example.com")
    assert r1.status_code == r2.status_code == 302
    assert r1["Location"] == r2["Location"]
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["invited@example.com"]
    p1 = public_client.get(r1["Location"]).content.decode().replace("invited@example.com", "X")
    p2 = other.get(r2["Location"]).content.decode().replace("stranger@example.com", "X")
    strip = lambda s: "".join(line for line in s.splitlines() if "csrf" not in line)  # noqa: E731
    assert strip(p1) == strip(p2)
    assert not CandidateOtp.objects.filter(email="stranger@example.com").exists()
    otp = CandidateOtp.objects.get(email="invited@example.com")
    assert otp.code_hash != otp_from_mail(mail.outbox)  # hashed at rest


def test_correct_code_sets_session_cookie(build, public_client):
    ns = build(email="ok@example.com")
    _ask(public_client, "ok@example.com")
    r = public_client.post("/candidate/login/code/", {"code": otp_from_mail(mail.outbox)})
    assert r.status_code == 302 and r["Location"] == "/candidate/"
    cookie = r.cookies[settings.CANDIDATE_COOKIE_NAME]
    assert cookie["httponly"] and cookie["samesite"] == "Lax" and int(cookie["max-age"]) == 7 * 86400
    sess = CandidateSession.objects.get(candidate=ns.cand)
    assert sess.refresh_token_hash != cookie.value
    home = public_client.get("/candidate/")
    assert home.status_code == 200 and ns.assessment.title.encode() in home.content


def test_wrong_codes_lock_for_15_minutes(build, public_client):
    build(email="lock@example.com")
    _ask(public_client, "lock@example.com")
    code = otp_from_mail(mail.outbox)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        r = public_client.post("/candidate/login/code/", {"code": wrong})
    assert b"locked" in r.content
    r = public_client.post("/candidate/login/code/", {"code": code})
    assert r.status_code == 200 and b"locked" in r.content
    assert CandidateOtp.objects.filter(email="lock@example.com", locked_until__gt=timezone.now()).exists()
    mail.outbox.clear()
    _ask(public_client, "lock@example.com")
    assert len(mail.outbox) == 0  # no new code while locked


def test_expired_code_rejected(build, public_client):
    build(email="exp@example.com")
    _ask(public_client, "exp@example.com")
    CandidateOtp.objects.filter(email="exp@example.com").update(expires_at=timezone.now() - timedelta(seconds=1))
    r = public_client.post("/candidate/login/code/", {"code": otp_from_mail(mail.outbox)})
    assert r.status_code == 200 and b"expired" in r.content


def test_split_digit_boxes_and_next_redirect(build, public_client):
    ns = build(email="next@example.com")
    public_client.get(f"/candidate/login/?next={ns.base}&email=next@example.com")
    public_client.post("/candidate/login/", {"email": "next@example.com", "next": ns.base})
    code = otp_from_mail(mail.outbox)
    r = public_client.post("/candidate/login/code/", {f"d{i + 1}": d for i, d in enumerate(code)})
    assert r["Location"] == ns.base


def test_logout_revokes_session(build, signin):
    ns = build(email="out@example.com")
    c = signin(ns.cand)
    assert c.get("/candidate/").status_code == 200
    c.post("/candidate/logout/")
    assert CandidateSession.objects.get(candidate=ns.cand).revoked_at is not None
    assert c.get("/candidate/").status_code == 302


def test_home_lists_both_tenants_without_leaks(build, signin):
    a = build("acme", "multi@example.com", title="Acme Python test")
    build("beta", "multi@example.com", title="Beta Java test")
    build("acme", "someone@example.com", title="Someone else's test")
    c = signin(a.cand)
    html = c.get("/candidate/").content.decode()
    assert "Acme Python test" in html and "Beta Java test" in html
    assert "Someone else" not in html
    # dedicated install: tenant host shows only that tenant's invitations
    t = signin(a.cand, host="acme.localhost")
    html = t.get("/candidate/").content.decode()
    assert "Acme Python test" in html and "Beta Java test" not in html


def test_home_open_redirects_to_runner(build, signin):
    ns = build(email="open@example.com")
    c = signin(ns.cand)
    r = c.get(f"/candidate/open/{ns.client.pk}/{ns.inv.pk}/")
    assert r.status_code == 302 and r["Location"] == ns.base
