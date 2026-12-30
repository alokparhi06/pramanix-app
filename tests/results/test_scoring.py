"""Scoring (PRD 8.3), integrity (8.4/8.9), finalize idempotency, coding pending, similarity (ACH-07)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.testing.services.integrity import integrity_for, label_for
from apps.testing.services.scoring import band_for, compare_patterns, finalize_attempt, recompute_result

from .conftest import make_mcq


@pytest.mark.parametrize("pct,band", [(100, "strong"), (80, "strong"), (79.99, "good"), (65, "good"),
                                      (64.9, "average"), (50, "average"), (49.99, "weak"), (0, "weak")])
def test_band_boundaries(pct, band):
    assert band_for(pct) == band


@pytest.mark.parametrize("score,label", [(100, "high"), (80, "high"), (79, "medium"), (55, "medium"),
                                         (54, "low"), (0, "low")])
def test_integrity_label_boundaries(score, label):
    assert label_for(score) == label


def test_basic_scoring_and_pass(paper_factory, hr_user):
    p = paper_factory(hr_user, n_mcq=4, pass_threshold=50)
    p.answer(0, [0])  # correct
    p.answer(1, [0])  # correct
    p.answer(2, [1])  # wrong
    # 3 skipped
    r = finalize_attempt(p.attempt, "manual")
    assert r.total_points == Decimal("4") and r.earned_points == Decimal("2")
    assert float(r.percentage) == 50.0 and r.band == "average" and r.passed is True
    assert r.answered_count == 3 and r.correct_count == 2
    assert r.section_scores["mcq"] == {"earned": 2.0, "total": 4.0, "pct": 50.0}
    assert r.skill_scores["Python"]["pct"] == 50.0  # Q0 right, Q2 wrong
    assert r.skill_scores["SQL"]["pct"] == 50.0  # Q1 right, Q3 skipped
    assert r.verification_id.startswith("PMX-") and len(r.verification_id) == 12
    assert 0 < r.time_used_sec <= 30 * 60
    p.attempt.refresh_from_db()
    assert p.attempt.status == "submitted" and p.attempt.submit_reason == "manual"
    p.invitation.refresh_from_db()
    p.application.refresh_from_db()
    assert p.invitation.status == "submitted" and p.application.status == "submitted"


def test_pass_threshold_boundary(paper_factory, hr_user):
    p = paper_factory(hr_user, n_mcq=5, pass_threshold=60)
    for i in range(3):
        p.answer(i, [0])
    r = finalize_attempt(p.attempt, "manual")
    assert float(r.percentage) == 60.0 and r.passed is True
    p2 = paper_factory(hr_user, n_mcq=5, pass_threshold=70)
    for i in range(3):
        p2.answer(i, [0])
    assert finalize_attempt(p2.attempt, "manual").passed is False


def test_negative_marking(paper_factory, hr_user):
    p = paper_factory(hr_user, n_mcq=4, negative=True)
    p.answer(0, [0])  # +1
    p.answer(1, [1])  # -0.25
    p.answer(2, [2])  # -0.25
    r = finalize_attempt(p.attempt, "manual")
    assert r.earned_points == Decimal("0.50")
    assert float(r.percentage) == 12.5
    from apps.testing.models import Answer

    wrong = Answer.objects.get(attempt=p.attempt, question_id=p.items[1][0].question_id)
    assert wrong.is_correct is False and wrong.points_awarded == Decimal("-0.25")


def test_negative_marking_never_below_zero(paper_factory, hr_user):
    p = paper_factory(hr_user, n_mcq=4, negative=True)
    for i in range(4):
        p.answer(i, [1])
    r = finalize_attempt(p.attempt, "manual")
    assert r.earned_points == Decimal("0") and float(r.percentage) == 0.0 and r.band == "weak"


def test_multi_select_exact_match(paper_factory, hr_user):
    from apps.assessments.models import AssessmentQuestion
    from apps.testing.models import AttemptQuestion

    p = paper_factory(hr_user, n_mcq=0)
    q, opts = make_mcq("Pick two", qtype="mcq_multi", options=(("A", True), ("B", True), ("C", False)))
    item = AssessmentQuestion.objects.create(assessment=p.assessment, question=q, section="mcq", points=2)
    p.items.append((item, opts))
    p.attempt.question_order = [str(q.id)]
    p.attempt.save()
    AttemptQuestion.objects.create(attempt=p.attempt, question=q, assessment_question=item, sequence=1,
                                   served_at=timezone.now())
    p.answer(0, [0])  # only one of two correct -> 0
    r = finalize_attempt(p.attempt, "manual")
    assert r.earned_points == Decimal("0")

    p2 = paper_factory(hr_user, n_mcq=0, assessment=p)
    p2.attempt.question_order = [str(q.id)]
    p2.attempt.save()
    p2.answer(0, [1, 0])
    assert finalize_attempt(p2.attempt, "manual").earned_points == Decimal("2")


def test_snapshot_options_used_for_grading(paper_factory, hr_user):
    """Grading uses the frozen snapshot when it carries option ids and correctness."""
    p = paper_factory(hr_user, n_mcq=1)
    item, opts = p.items[0]
    item.snapshot = {"text": "Frozen Q", "options": [
        {"id": str(opts[0].id), "text": "A", "is_correct": False},
        {"id": str(opts[1].id), "text": "B", "is_correct": True},
        {"id": str(opts[2].id), "text": "C", "is_correct": False}]}
    item.save()
    p.answer(0, [1])
    assert finalize_attempt(p.attempt, "manual").earned_points == Decimal("1")


def test_finalize_is_idempotent(paper_factory, hr_user, mailoutbox_clear, django_capture_on_commit_callbacks):
    p = paper_factory(hr_user, n_mcq=3)
    p.answer(0, [0])
    with django_capture_on_commit_callbacks(execute=True):
        r1 = finalize_attempt(p.attempt, "timeout")
    with django_capture_on_commit_callbacks(execute=True):
        r2 = finalize_attempt(p.attempt, "manual")
    assert r1.pk == r2.pk and r1.verification_id == r2.verification_id
    from apps.assessments.models import Question
    from apps.testing.models import Result

    assert Result.objects.filter(attempt=p.attempt).count() == 1
    p.attempt.refresh_from_db()
    assert p.attempt.submit_reason == "timeout"
    q0 = Question.objects.get(pk=p.items[0][0].question_id)
    assert q0.times_served == 1 and q0.times_correct == 1  # stats not double counted
    assert len(mailoutbox_clear) == 1
    assert hr_user.email in mailoutbox_clear[0].to
    assert str(p.attempt.pk) in mailoutbox_clear[0].alternatives[0][0]


def test_superseded_keeps_invitation_and_skips_email(paper_factory, hr_user, mailoutbox_clear,
                                                     django_capture_on_commit_callbacks):
    p = paper_factory(hr_user, n_mcq=2)
    p.invitation.status = "superseded"
    p.invitation.save()
    with django_capture_on_commit_callbacks(execute=True):
        finalize_attempt(p.attempt, "superseded")
    p.invitation.refresh_from_db()
    p.application.refresh_from_db()
    assert p.invitation.status == "superseded" and p.application.status == "in_progress"
    assert mailoutbox_clear == []


def test_coding_pending_then_recompute(paper_factory, hr_user):
    p = paper_factory(hr_user, n_mcq=2, coding=1)
    p.answer(0, [0])
    p.answer(1, [0])
    sub = p.submit_code(2, status="queued")
    r = finalize_attempt(p.attempt, "manual")
    assert r.coding_pending is True and r.total_points == Decimal("12") and r.earned_points == Decimal("2")
    sub.status, sub.points_earned = "graded", Decimal("7.5")
    sub.save()
    r2 = recompute_result(p.attempt)
    assert r2.pk == r.pk and r2.verification_id == r.verification_id
    assert r2.coding_pending is False and r2.earned_points == Decimal("9.50")
    assert r2.section_scores["coding"]["pct"] == 75.0


def test_integrity_weights_dedupe_and_floor(paper_factory, hr_user):
    from apps.org.models import OrgSettings
    from apps.testing.models import ProctoringEvent

    org = OrgSettings.get_solo()
    org.integrity_weights = {**org.integrity_weights, "tab_switch": 10}
    org.save()
    p = paper_factory(hr_user, n_mcq=1)
    t0 = timezone.now()

    def ev(etype, seconds):
        e = ProctoringEvent.objects.create(attempt=p.attempt, type=etype, severity="medium")
        ProctoringEvent.objects.filter(pk=e.pk).update(server_ts=t0 + timedelta(seconds=seconds))

    ev("tab_switch", 0)
    ev("tab_switch", 10)  # within 30 s -> not counted
    ev("tab_switch", 29)  # still within 30 s of the counted one
    ev("tab_switch", 31)  # counted
    ev("paste_attempt", 5)  # 3
    ev("snapshot", 6)  # weight 0, not a flag
    score, label, flags = integrity_for(p.attempt)
    assert score == 100 - 10 - 10 - 3 and label == "medium"
    assert flags == {"tab_switch": 4, "paste_attempt": 1}
    counted = list(ProctoringEvent.objects.filter(attempt=p.attempt, type="tab_switch")
                   .order_by("server_ts").values_list("counted", "weight_applied"))
    assert counted == [(True, 10), (False, 0), (False, 0), (True, 10)]

    for i in range(6):
        ev("multiple_faces", 100 + i * 40)  # 6 x 20 = 120 -> floor 0
    score, label, _ = integrity_for(p.attempt)
    assert score == 0 and label == "low"


def test_integrity_never_changes_score_or_status(paper_factory, hr_user):
    from apps.testing.models import ProctoringEvent

    p = paper_factory(hr_user, n_mcq=2, pass_threshold=50)
    p.answer(0, [0])
    p.answer(1, [0])
    base = timezone.now()
    for i in range(5):
        e = ProctoringEvent.objects.create(attempt=p.attempt, type="session_replaced", severity="high")
        ProctoringEvent.objects.filter(pk=e.pk).update(server_ts=base + timedelta(minutes=i))
    r = finalize_attempt(p.attempt, "manual")
    assert r.integrity_label == "low" and r.integrity_score == 0
    assert float(r.percentage) == 100.0 and r.passed is True
    p.application.refresh_from_db()
    assert p.application.status == "submitted"


def test_compare_patterns_rules():
    a = {str(i): ("x",) for i in range(5)}
    assert compare_patterns(a, dict(a)) == (5, 1.0)
    assert compare_patterns({k: v for k, v in list(a.items())[:4]}, a) is None  # fewer than 5 wrong
    b = dict(a)
    b["0"] = ("y",)
    b["1"] = ("y",)
    assert compare_patterns(a, b) is None  # 3/5 = 60%


def test_similarity_flag(paper_factory, hr_user):
    p1 = paper_factory(hr_user, n_mcq=6)
    p2 = paper_factory(hr_user, n_mcq=0, assessment=p1)
    p3 = paper_factory(hr_user, n_mcq=0, assessment=p1)
    for i in range(5):
        p1.answer(i, [1])
        p2.answer(i, [1])
        p3.answer(i, [2])  # different wrong options
    p1.answer(5, [0])
    p2.answer(5, [0])
    p3.answer(5, [0])
    r1 = finalize_attempt(p1.attempt, "manual")
    assert r1.similarity_flags == []
    r2 = finalize_attempt(p2.attempt, "manual")
    r3 = finalize_attempt(p3.attempt, "manual")
    r1.refresh_from_db()
    assert [f["attempt_id"] for f in r2.similarity_flags] == [str(p1.attempt.pk)]
    assert [f["attempt_id"] for f in r1.similarity_flags] == [str(p2.attempt.pk)]
    assert r2.similarity_flags[0]["identical_wrong"] == 5
    assert r3.similarity_flags == []
