"""Fixtures for AI module tests (fake provider, fake Judge0, catalog seeded)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone


@pytest.fixture(autouse=True)
def _ai_settings(settings):
    settings.AI_PROVIDER = "fake"
    settings.JUDGE0_MODE = "fake"
    settings.AI_RETRY_BACKOFF_SECONDS = 0
    settings.PRAMANIX_MASTER_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


@pytest.fixture
def catalog(tenant):
    from apps.ai.management.commands.load_default_catalog import load_default_catalog

    return load_default_catalog()


JD_TEXT = """We are hiring a backend engineer.
Requirements:
- 3+ years of Python and strong Django experience
- PostgreSQL and REST APIs
Nice to have:
- Docker
- AWS
"""

RESUME_TEXT = """Priya Sharma
Senior Software Engineer
priya.sharma@example.com | +91 98765 43210
Location: Pune, India
Experience: 5 years
Software Engineer at Acme Corp 2021 - present
Developer at Beta Labs 2019 - 2021
Skills: Python (4 years), Django, Postgres, Docker, JS
B.Tech Computer Science, Pune University
AWS Certified Cloud Practitioner
"""


@pytest.fixture
def jd(tenant, hr_user):
    from apps.hiring.models import JobDescription

    return JobDescription.objects.create(title="Backend Engineer", description_text=JD_TEXT, owner=hr_user,
                                         experience_min=Decimal("3"), experience_max=Decimal("6"))


@pytest.fixture
def org_candidate(tenant, hr_user):
    from apps.hiring.models import OrgCandidate

    return OrgCandidate.objects.create(email="priya@example.com", name="Priya Sharma", owner=hr_user,
                                       resume_text=RESUME_TEXT)


@pytest.fixture
def application(jd, org_candidate, hr_user):
    from apps.hiring.models import Application

    return Application.objects.create(jd=jd, org_candidate=org_candidate, owner=hr_user)


@pytest.fixture
def make_assessment(tenant, hr_user):
    def factory(**kw):
        from apps.assessments.models import Assessment

        defaults = {"title": "Python check", "purpose": "skill_based", "created_by": hr_user,
                    "skills": [{"name": "Python", "count": 6, "type": "mcq"}], "question_count": 6,
                    "difficulty_profile": "mid", "bank_mix_pct": 0, "language": "en"}
        defaults.update(kw)
        return Assessment.objects.create(**defaults)

    return factory


@pytest.fixture
def make_bank_question(tenant):
    def factory(skill="Python", difficulty="medium", qtype="mcq_single", text=None, served=0, correct=0):
        from apps.ai.services import content_hash
        from apps.assessments.models import Question, QuestionMcq

        text = text or f"Bank question {Question.objects.count() + 1} about {skill}?"
        q = Question.objects.create(type=qtype, text=text, skill_name=skill, difficulty=difficulty,
                                    explanation="Because.", source="ai", status="approved",
                                    content_hash=content_hash(text, ["Right"]), times_served=served,
                                    times_correct=correct)
        opts = ["Right", "Wrong A", "Wrong B", "Wrong C"] if qtype != "true_false" else ["Right", "Wrong A"]
        for i, o in enumerate(opts):
            QuestionMcq.objects.create(question=q, position=i + 1, text=o, is_correct=(i == 0))
        return q

    return factory


@pytest.fixture
def serve_to(tenant, hr_user):
    """serve_to(org_candidate, question, days_ago) records an attempt that served `question`."""

    def factory(oc, question, days_ago=10):
        import uuid

        from apps.assessments.models import Assessment, AssessmentQuestion, Invitation
        from apps.testing.models import Attempt, AttemptQuestion

        past = Assessment.objects.create(title="Old paper", created_by=hr_user, status="approved",
                                         org_candidate=oc)
        aq = AssessmentQuestion.objects.create(assessment=past, question=question, sequence=1)
        when = timezone.now() - timedelta(days=days_ago)
        inv = Invitation.objects.create(assessment=past, org_candidate=oc, candidate_id=uuid.uuid4(),
                                        token_hash=uuid.uuid4().hex, expires_at=when + timedelta(days=3),
                                        sent_by=hr_user, status="submitted")
        att = Attempt.objects.create(invitation=inv, assessment=past, candidate_id=inv.candidate_id,
                                     started_at=when, deadline_at=when + timedelta(minutes=30), status="submitted")
        AttemptQuestion.objects.create(attempt=att, question=question, assessment_question=aq, sequence=1)
        return att

    return factory
