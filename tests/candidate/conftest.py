"""Fixtures for the candidate area: invitations built directly in a tenant schema, signed-in candidate clients."""
from __future__ import annotations

import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.test import Client as HttpClient
from django.utils import timezone
from django_tenants.utils import tenant_context


def _hr(slug):
    from apps.accounts.models import User

    user = User.objects.filter(email=f"hr@{slug}.test").first()
    if user is None:
        user = User(email=f"hr@{slug}.test", name="Hari HR", role="hr")
        user.set_permanent_password("Passw0rd!x")
        user.save()
    return user


@pytest.fixture
def build(db):
    """build(slug, email, mcq=3, coding=0, profile={}, ...) -> namespace(client, inv, raw, cand, oc, assessment)."""
    from apps.assessments.invitations import sync_index
    from apps.assessments.models import (
        Assessment,
        AssessmentProctoring,
        AssessmentQuestion,
        CodingProblem,
        Invitation,
        ProblemStarterCode,
        ProblemTestCase,
        Question,
        QuestionMcq,
    )
    from apps.candidates_global.models import Candidate
    from apps.core.security import encrypt, hash_token, new_token
    from apps.hiring.models import OrgCandidate
    from apps.tenancy.models import Client

    def factory(slug="acme", email="cand@example.com", *, mcq=3, coding=0, profile=None, duration=30,
                expires_hours=48, difficulty="easy", title="Backend Engineer test"):
        client = Client.objects.get(slug=slug)
        cand, _ = Candidate.objects.get_or_create(email=email, defaults={"name": "Cara Candidate"})
        with tenant_context(client):
            hr = _hr(slug)
            oc, _ = OrgCandidate.objects.get_or_create(
                email=email, defaults={"name": "Cara Candidate", "owner": hr, "candidate_id": cand.pk,
                                       "phone": "+91 98765 43210", "resume_path": "resumes/cara.pdf",
                                       "resume_text": "Cara's resume"})
            a = Assessment.objects.create(title=title, created_by=hr, status="approved", duration_min=duration,
                                          question_count=max(5, mcq + coding), coding_count=coding)
            for i in range(mcq):
                q = Question.objects.create(type="mcq_single", text=f"Question **{i + 1}**?", skill_name="Python",
                                            difficulty=difficulty, status="approved")
                for p in range(4):
                    QuestionMcq.objects.create(question=q, position=p, text=f"Option {p}", is_correct=p == 0)
                AssessmentQuestion.objects.create(assessment=a, question=q, section="mcq", sequence=i, points=1)
            for i in range(coding):
                q = Question.objects.create(type="coding", title=f"Sum {i}", text="Add two numbers.",
                                            skill_name="Algorithms", difficulty="medium", status="approved")
                CodingProblem.objects.create(question=q, allowed_languages=["python", "javascript"],
                                             verification_status="passed")
                ProblemStarterCode.objects.create(question=q, language="python", code="print(1)")
                ProblemTestCase.objects.create(question=q, visibility="visible", input="1 2", expected_output="3")
                ProblemTestCase.objects.create(question=q, visibility="hidden", input="2 2", expected_output="4",
                                               weight=1, sequence=1)
                ProblemTestCase.objects.create(question=q, visibility="hidden", input="5 5", expected_output="10",
                                               weight=3, sequence=2)
                AssessmentQuestion.objects.create(assessment=a, question=q, section="coding", sequence=i, points=10)
            prof = {"layer1_enabled": True, "max_focus_events": 3, "layer2_enabled": False,
                    "layer3_enabled": False, "shuffle": True, "per_question_timer": False,
                    "no_back_navigation": False}
            prof.update(profile or {})
            AssessmentProctoring.objects.create(assessment=a, frozen_at=timezone.now(), **prof)
            raw = new_token(24)
            inv = Invitation.objects.create(
                assessment=a, org_candidate=oc, candidate_id=cand.pk, token_hash=hash_token(raw),
                token_enc=encrypt(raw), expires_at=timezone.now() + timedelta(hours=expires_hours), sent_by=hr,
                sent_at=timezone.now())
            sync_index(inv)
        return SimpleNamespace(client=client, inv=inv, raw=raw, cand=cand, oc=oc, assessment=a, slug=slug,
                               base=f"/t/{slug}/{raw}/")

    return factory


@pytest.fixture
def signin(db):
    """signin(candidate, host='localhost') -> test client with a live candidate session cookie."""
    from apps.candidates_global.models import CandidateSession
    from apps.core.security import hash_token, new_token

    def factory(cand, host="localhost"):
        raw = new_token(32)
        CandidateSession.objects.create(candidate=cand, refresh_token_hash=hash_token(raw),
                                        expires_at=timezone.now() + timedelta(days=7))
        c = HttpClient(HTTP_HOST=host)
        c.cookies[settings.CANDIDATE_COOKIE_NAME] = raw
        return c

    return factory


class Runner:
    """Small JSON driver for the runner API."""

    def __init__(self, client, base):
        self.c, self.base, self.key = client, base, ""

    def post(self, path, body=None, **extra):
        return self.c.post(self.base + path, data=body or {}, content_type="application/json",
                           HTTP_X_ATTEMPT_SESSION=self.key, **extra)

    def get(self, path, **extra):
        return self.c.get(self.base + path, HTTP_X_ATTEMPT_SESSION=self.key, **extra)

    def start(self):
        r = self.c.post(self.base + "start/", {"consent": "1"})
        assert r.status_code == 302, r.content[:400]
        return r

    def handshake(self, prev=""):
        r = self.post("api/session/", {"prev_key": prev})
        assert r.status_code == 200, r.content
        self.key = r.json()["session_key"]
        return r.json()


@pytest.fixture
def runner():
    return Runner


def otp_from_mail(outbox) -> str:
    body = outbox[-1].body
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", body)
    assert m, body
    return m.group(1)


def attempt_of(ns):
    from apps.testing.models import Attempt

    with tenant_context(ns.client):
        return Attempt.objects.get(invitation_id=ns.inv.pk)


@pytest.fixture(autouse=True)
def _master_key(settings):
    import base64

    settings.PRAMANIX_MASTER_KEY = base64.b64encode(b"k" * 32).decode()
