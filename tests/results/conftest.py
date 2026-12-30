"""Factories for result tests: a paper with MCQs (and optionally coding), an invitation and an attempt."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone


def make_mcq(text, skill="Python", options=(("A", True), ("B", False), ("C", False)), qtype="mcq_single",
             difficulty="medium"):
    from apps.assessments.models import Question, QuestionMcq

    q = Question.objects.create(type=qtype, text=text, skill_name=skill, difficulty=difficulty,
                                status="approved", explanation="Because.")
    opts = [QuestionMcq.objects.create(question=q, position=i, text=t, is_correct=c)
            for i, (t, c) in enumerate(options)]
    return q, opts


class Paper:
    """Holds the objects of one assessment sitting."""

    def __init__(self, owner, *, n_mcq=4, negative=False, pass_threshold=60, coding=0, candidate_email=None,
                 assessment=None, jd=None):
        from apps.assessments.models import Assessment, AssessmentQuestion, Invitation
        from apps.hiring.models import Application, JobDescription, OrgCandidate
        from apps.testing.models import Attempt, AttemptQuestion

        self.owner = owner
        if assessment is None:
            self.jd = jd or JobDescription.objects.create(title="Backend Engineer", description_text="x",
                                                          owner=owner, status="open")
            self.assessment = Assessment.objects.create(
                title="Python test", jd=self.jd, created_by=owner, negative_marking=negative,
                pass_threshold=pass_threshold, duration_min=30, status="approved")
            self.items = []
            for i in range(n_mcq):
                q, opts = make_mcq(f"Q{i}", skill="Python" if i % 2 == 0 else "SQL")
                self.items.append((AssessmentQuestion.objects.create(
                    assessment=self.assessment, question=q, section="mcq", sequence=i, points=1), opts))
            for j in range(coding):
                from apps.assessments.models import Question

                q = Question.objects.create(type="coding", title=f"Code {j}", text="Solve", skill_name="Python",
                                            status="approved")
                self.items.append((AssessmentQuestion.objects.create(
                    assessment=self.assessment, question=q, section="coding", sequence=100 + j, points=10), []))
        else:
            self.assessment, self.jd = assessment.assessment, assessment.jd
            self.items = assessment.items
        from apps.candidates_global.models import Candidate

        email = candidate_email or f"cand-{uuid.uuid4().hex[:8]}@x.test"
        self.person = Candidate.objects.create(email=email, name=f"Cand {email[:9]}")
        self.candidate = OrgCandidate.objects.create(email=email, name=f"Cand {email[:9]}", owner=owner,
                                                     candidate_id=self.person.pk)
        self.application = Application.objects.create(jd=self.jd, org_candidate=self.candidate, owner=owner,
                                                       status="in_progress")
        now = timezone.now()
        self.invitation = Invitation.objects.create(
            assessment=self.assessment, org_candidate=self.candidate, application=self.application,
            candidate_id=self.candidate.candidate_id, token_hash=hashlib.sha256(secrets.token_bytes(16)).hexdigest(),
            status="in_progress", expires_at=now + timedelta(days=2), sent_by=owner, sent_at=now)
        self.attempt = Attempt.objects.create(
            invitation=self.invitation, assessment=self.assessment, candidate_id=self.candidate.candidate_id,
            started_at=now - timedelta(minutes=12), deadline_at=now + timedelta(minutes=18),
            question_order=[str(it.question_id) for it, _ in self.items])
        for seq, (it, _) in enumerate(self.items, start=1):
            AttemptQuestion.objects.create(attempt=self.attempt, question_id=it.question_id, assessment_question=it,
                                           sequence=seq, served_at=now)

    def answer(self, index, option_indexes, ms=4000):
        from apps.testing.models import Answer

        item, opts = self.items[index]
        return Answer.objects.update_or_create(
            attempt=self.attempt, question_id=item.question_id,
            defaults={"selected": [str(opts[i].id) for i in option_indexes], "time_spent_ms": ms,
                      "answered_at": timezone.now()})[0]

    def submit_code(self, index, status="graded", points=Decimal("0")):
        from apps.testing.models import CodingSubmission

        item, _ = self.items[index]
        return CodingSubmission.objects.create(attempt=self.attempt, question_id=item.question_id,
                                               language="python", source_code="print(1)", status=status,
                                               points_earned=points, submitted_at=timezone.now())


@pytest.fixture
def paper_factory(tenant):
    return Paper


@pytest.fixture
def mailoutbox_clear(settings):
    from django.core import mail

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    mail.outbox = []
    return mail.outbox
