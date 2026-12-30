"""Factories for assessments tests. All objects are created inside the acme schema (tenant fixture)."""
from __future__ import annotations

from decimal import Decimal

import pytest

from apps.assessments import services
from apps.assessments.models import (
    Assessment,
    AssessmentProctoring,
    AssessmentQuestion,
    AssessmentStatus,
    CodingProblem,
    ProblemStarterCode,
    ProblemTestCase,
    Question,
    QuestionMcq,
    QuestionStatus,
    QuestionType,
    Section,
    VerificationStatus,
)
from apps.core.security import encrypt


@pytest.fixture(autouse=True)
def master_key(settings):
    """Tests run with DEBUG off, so give the AES-GCM helpers a key."""
    import base64

    if not settings.PRAMANIX_MASTER_KEY:
        settings.PRAMANIX_MASTER_KEY = base64.b64encode(b"k" * 32).decode()


@pytest.fixture(autouse=True)
def no_ai_jobs(monkeypatch):
    """AI jobs are owned by apps.ai; here we only record that they were started."""
    started = []

    class FakeJob:
        def __init__(self, kind, target):
            self.kind, self.target, self.pk, self.status, self.progress = kind, target, None, "queued", 0

    def fake_start(kind, target, params=None, user=None):
        started.append((kind, target, params))
        return FakeJob(kind, target)

    monkeypatch.setattr(services, "start_ai_job", fake_start)
    return started


def make_mcq(skill="Python", difficulty="medium", status=QuestionStatus.DRAFT, text=None, served=0, correct=0):
    text = text or f"What is {skill} {Question.objects.count()}?"
    q = Question.objects.create(type=QuestionType.MCQ_SINGLE, text=text,
                                skill_name=skill, difficulty=difficulty, explanation="Because.", status=status,
                                times_served=served, times_correct=correct)
    for i, t in enumerate(["Alpha", "Beta", "Gamma", "Delta"], start=1):
        QuestionMcq.objects.create(question=q, position=i, text=t, is_correct=(i == 1))
    return q


def make_coding(skill="Python", verification=VerificationStatus.PASSED, status=QuestionStatus.DRAFT):
    q = Question.objects.create(type=QuestionType.CODING, title="Sum two numbers", text="Read a and b; print a+b.",
                                skill_name=skill, difficulty="medium", status=status, default_points=Decimal(10))
    CodingProblem.objects.create(question=q, time_limit_ms=2000, memory_mb=256, allowed_languages=["python"],
                                 reference_language="python",
                                 reference_solution_enc=encrypt("a,b=map(int,input().split());print(a+b)"),
                                 verification_status=verification)
    ProblemStarterCode.objects.create(question=q, language="python", code="# your code")
    for i in range(2):
        ProblemTestCase.objects.create(question=q, visibility="visible", input=f"{i} 1", expected_output=str(i + 1),
                                       sequence=i + 1)
    for i in range(5):
        ProblemTestCase.objects.create(question=q, visibility="hidden", input=f"{i} 2", expected_output=str(i + 2),
                                       sequence=i + 1)
    return q


def make_paper(user, n=5, status=AssessmentStatus.REVIEW, coding=None, title="Python paper", **kw):
    a = Assessment.objects.create(title=title, status=status, created_by=user, purpose=kw.pop("purpose", "template"),
                                  skills=[{"name": "Python", "count": n, "type": "mcq"}], question_count=n, **kw)
    AssessmentProctoring.objects.create(assessment=a, **services.proctoring_initial())
    for i in range(n):
        AssessmentQuestion.objects.create(assessment=a, question=make_mcq(), section=Section.MCQ, sequence=i + 1)
    if coding is not None:
        AssessmentQuestion.objects.create(assessment=a, question=coding, section=Section.CODING, sequence=1,
                                          points=Decimal(10))
    return a


@pytest.fixture
def org_candidate(admin_user):
    from apps.hiring.models import OrgCandidate

    return OrgCandidate.objects.create(email="Asha.Rao@Example.com", name="Asha Rao", owner=admin_user,
                                       total_experience_years=Decimal("4.0"))


@pytest.fixture
def application(admin_user, org_candidate):
    from apps.hiring.models import Application, CandidateSkill, JdSkill, JobDescription

    jd = JobDescription.objects.create(title="Backend Engineer", description_text="Python, Django, SQL",
                                       owner=admin_user, status="open", seniority="mid")
    JdSkill.objects.create(jd=jd, skill_name="Python", importance="core")
    JdSkill.objects.create(jd=jd, skill_name="Django", importance="core")
    JdSkill.objects.create(jd=jd, skill_name="Docker", importance="nice")
    CandidateSkill.objects.create(org_candidate=org_candidate, skill_name="Python")
    return Application.objects.create(jd=jd, org_candidate=org_candidate, owner=admin_user, status="scanned")


@pytest.fixture
def approved_paper(admin_user):
    a = make_paper(admin_user)
    services.approve(a, admin_user)
    a.refresh_from_db()
    return a
