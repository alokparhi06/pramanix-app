"""Grading, results and submission side effects (PRD 8.3, RES-01, COD-12, ACH-07).

Public interface (docs/CONTRACTS.md section 4):
    finalize_attempt(attempt, reason) -> Result     idempotent; called by the runner and by re-issue
    recompute_result(attempt) -> Result             after coding grading finishes or a regrade
    band_for(pct) -> str
"""
from __future__ import annotations

import base64
import logging
import secrets
from decimal import ROUND_HALF_UP, Decimal

from django.db import connection, transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

log = logging.getLogger(__name__)

ZERO = Decimal("0")
NEGATIVE_FRACTION = Decimal("0.25")
SIMILARITY_MIN_WRONG = 5
SIMILARITY_RATIO = 0.8
CHOICE_TYPES = ("mcq_single", "mcq_multi", "true_false")
BAND_LABELS = {"strong": gettext_lazy("Strong"), "good": gettext_lazy("Good"),
               "average": gettext_lazy("Average"), "weak": gettext_lazy("Weak")}


# --------------------------------------------------------------------------- small helpers
def band_for(pct) -> str:
    from apps.testing.models import Band

    p = float(pct or 0)
    if p >= 80:
        return str(Band.STRONG)
    if p >= 65:
        return str(Band.GOOD)
    if p >= 50:
        return str(Band.AVERAGE)
    return str(Band.WEAK)


def _q2(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _pct(earned: Decimal, total: Decimal) -> float:
    if not total:
        return 0.0
    return float(_q2(max(earned, ZERO) / total * 100))


def new_verification_id() -> str:
    from apps.testing.models import Result

    while True:
        raw = base64.b32encode(secrets.token_bytes(5)).decode("ascii")[:8]
        vid = f"PMX-{raw}"
        if not Result.objects.filter(verification_id=vid).exists():
            return vid


# --------------------------------------------------------------------------- paper content
def paper_items(attempt) -> list:
    """AssessmentQuestions of this attempt in the order the candidate saw them."""
    from apps.assessments.models import AssessmentQuestion

    items = list(AssessmentQuestion.objects.filter(assessment_id=attempt.assessment_id)
                 .select_related("question").order_by("section", "sequence"))
    order = [str(q) for q in (attempt.question_order or [])]
    if order:
        pos = {qid: i for i, qid in enumerate(order)}
        items = [it for it in items if str(it.question_id) in pos]
        items.sort(key=lambda it: pos[str(it.question_id)])
    return items


def question_content(item) -> dict:
    """Frozen content of a paper item: snapshot first (AssessmentQuestion.snapshot), live question as fallback.

    Returns {type, title, text, skill, difficulty, explanation, options: [{id, text, is_correct}]}."""
    q = item.question
    snap = item.snapshot if isinstance(item.snapshot, dict) else {}
    qtype = snap.get("type") or q.type
    content = {
        "type": qtype,
        "title": snap.get("title") or q.title,
        "text": snap.get("text") or q.text,
        "skill": snap.get("skill_name") or snap.get("skill") or q.skill_name,
        "difficulty": snap.get("difficulty") or q.difficulty,
        "explanation": snap.get("explanation", q.explanation) or "",
        "options": [],
    }
    if qtype in CHOICE_TYPES:
        live = list(q.options.all().order_by("position"))
        snap_opts = snap.get("options") if isinstance(snap.get("options"), list) else None
        if snap_opts:
            opts = []
            for i, o in enumerate(snap_opts):
                if not isinstance(o, dict):
                    continue
                oid = o.get("id") or (str(live[i].id) if i < len(live) else str(i))
                correct = o.get("is_correct")
                if correct is None and i < len(live):
                    correct = live[i].is_correct
                opts.append({"id": str(oid), "text": o.get("text", ""), "is_correct": bool(correct)})
            content["options"] = opts
        else:
            content["options"] = [{"id": str(o.id), "text": o.text, "is_correct": o.is_correct} for o in live]
    return content


# --------------------------------------------------------------------------- grading
def _grade(attempt) -> dict:
    """Grade every answer and coding submission. Writes Answer.is_correct / points_awarded. Returns aggregates."""
    from apps.testing.models import Answer, CodingSubmission, SubmissionStatus

    negative = bool(attempt.assessment.negative_marking)
    answers = {a.question_id: a for a in Answer.objects.filter(attempt=attempt)}
    submissions = {s.question_id: s for s in CodingSubmission.objects.filter(attempt=attempt)}
    total = earned = ZERO
    sections: dict[str, list[Decimal]] = {}
    skills: dict[str, list[Decimal]] = {}
    answered = correct = 0
    coding_pending = False
    correct_qids: list = []
    wrong_pattern: dict[str, list[str]] = {}
    changed_answers = []

    for item in paper_items(attempt):
        content = question_content(item)
        points = Decimal(item.points or 0)
        got = ZERO
        section = "coding" if (item.section == "coding" or content["type"] == "coding") else "mcq"
        if section == "coding":
            sub = submissions.get(item.question_id)
            if sub is not None:
                answered += 1
                if sub.status == SubmissionStatus.GRADED:
                    got = min(Decimal(sub.points_earned or 0), points)
                    if points and got >= points:
                        correct += 1
                        correct_qids.append(item.question_id)
                else:
                    coding_pending = True
        else:
            ans = answers.get(item.question_id)
            selected = [str(s) for s in (ans.selected if ans and isinstance(ans.selected, list) else [])]
            if ans is not None:
                if selected:
                    answered += 1
                    right = {o["id"] for o in content["options"] if o["is_correct"]}
                    is_correct = bool(right) and set(selected) == right
                    if is_correct:
                        got = points
                        correct += 1
                        correct_qids.append(item.question_id)
                    else:
                        got = -_q2(points * NEGATIVE_FRACTION) if negative else ZERO
                        wrong_pattern[str(item.question_id)] = sorted(selected)
                    new_correct, new_points = is_correct, _q2(got)
                else:
                    new_correct, new_points = None, ZERO
                if ans.is_correct != new_correct or ans.points_awarded != new_points:
                    ans.is_correct, ans.points_awarded = new_correct, new_points
                    changed_answers.append(ans)
        total += points
        earned += got
        for bucket, key in ((sections, section), (skills, content["skill"] or _("General"))):
            acc = bucket.setdefault(str(key), [ZERO, ZERO])
            acc[0] += got
            acc[1] += points

    if changed_answers:
        Answer.objects.bulk_update(changed_answers, ["is_correct", "points_awarded"])

    def pack(bucket, with_band=False):
        out = {}
        for key, (e, t) in bucket.items():
            e = max(e, ZERO)
            row = {"earned": float(_q2(e)), "total": float(_q2(t)), "pct": _pct(e, t)}
            if with_band:
                row["band"] = band_for(row["pct"])
            out[key] = row
        return out

    return {
        "total": _q2(total), "earned": _q2(max(earned, ZERO)), "sections": pack(sections),
        "skills": pack(skills, with_band=True), "answered": answered, "correct": correct,
        "coding_pending": coding_pending, "correct_qids": correct_qids, "wrong_pattern": wrong_pattern,
        "answered_qids": [qid for qid, a in answers.items() if a.selected] + list(submissions.keys()),
    }


def _time_used(attempt) -> int:
    end = attempt.submitted_at or timezone.now()
    used = int((end - attempt.started_at).total_seconds())
    limit = int((attempt.deadline_at - attempt.started_at).total_seconds()) if attempt.deadline_at else used
    return max(0, min(used, max(limit, 0)))


def _apply(result, attempt, graded: dict) -> None:
    from .integrity import integrity_for

    pct = _pct(graded["earned"], graded["total"])
    result.total_points = graded["total"]
    result.earned_points = graded["earned"]
    result.percentage = Decimal(str(pct))
    result.band = band_for(pct)
    result.passed = pct >= float(attempt.assessment.pass_threshold)
    result.section_scores = graded["sections"]
    result.skill_scores = graded["skills"]
    result.answered_count = graded["answered"]
    result.correct_count = graded["correct"]
    result.time_used_sec = _time_used(attempt)
    result.coding_pending = graded["coding_pending"]
    # integrity is a separate signal; it never feeds into score, pass or status (PRC-20)
    score, label, flags = integrity_for(attempt)
    result.integrity_score, result.integrity_label, result.integrity_flags = score, label, flags
    result.computed_at = timezone.now()


# --------------------------------------------------------------------------- side effects
def _update_question_stats(attempt, graded: dict) -> None:
    from apps.assessments.models import Question, QuestionStatus
    from apps.testing.models import AttemptQuestion

    served_rows = AttemptQuestion.objects.filter(attempt=attempt)
    if served_rows.exists():
        served = set(served_rows.filter(served_at__isnull=False).values_list("question_id", flat=True))
        served |= set(graded["answered_qids"])
    else:
        served = {it.question_id for it in paper_items(attempt)}
    if not served:
        return
    bank = Question.objects.filter(status=QuestionStatus.APPROVED)
    bank.filter(pk__in=served).update(times_served=F("times_served") + 1)
    correct = set(graded["correct_qids"]) & served
    if correct:
        bank.filter(pk__in=correct).update(times_correct=F("times_correct") + 1)


def _sync_index(invitation) -> None:
    try:
        from apps.assessments.invitations import sync_index
    except ImportError:
        return
    try:
        sync_index(invitation)
    except Exception:  # noqa: BLE001 — the public index is a convenience copy; never fail a submission over it
        log.exception("sync_index failed invitation=%s", invitation.pk)


def _hr_owner(invitation):
    oc = invitation.org_candidate
    if invitation.application_id and invitation.application and invitation.application.owner_id:
        return invitation.application.owner
    return getattr(oc, "owner", None) or invitation.sent_by


def _branding() -> dict:
    from apps.org.models import OrgSettings

    org = OrgSettings.get_cached()
    return {"org_name": org.org_name, "brand_color": org.brand_color, "footer": org.report_footer or None}


def _tenant_slug() -> str:
    """Slug of the current client; works inside schema_context() (FakeTenant) as well as in requests."""
    slug = getattr(getattr(connection, "tenant", None), "slug", None)
    if slug:
        return slug
    from apps.tenancy.models import Client

    return Client.objects.filter(schema_name=connection.schema_name).values_list("slug", flat=True).first() or ""


def result_link(attempt) -> str:
    from apps.core.urls_util import tenant_url

    return tenant_url(_tenant_slug(), reverse("results:detail", kwargs={"attempt_id": attempt.pk}))


def notify_submitted(result) -> None:
    """9.2 'Assessment submitted' to the HR owner: candidate, score, band, integrity label, link."""
    from apps.core.emails import send_email

    from .integrity import INTEGRITY_LABELS

    attempt = result.attempt
    invitation = attempt.invitation
    owner = _hr_owner(invitation)
    if owner is None or not getattr(owner, "email", ""):
        return
    lang = getattr(owner, "preferred_language", "") or None
    from django.utils import translation

    with translation.override(lang or translation.get_language()):
        subject = _("Assessment submitted: %(name)s") % {"name": invitation.org_candidate.name}
        send_email(owner.email, subject, "result_submitted", {
            **_branding(), "candidate_name": invitation.org_candidate.name,
            "assessment_title": attempt.assessment.title, "percentage": result.percentage,
            "band": str(BAND_LABELS.get(result.band, result.band)), "passed": result.passed,
            "integrity_label": str(INTEGRITY_LABELS.get(result.integrity_label, "")),
            "coding_pending": result.coding_pending, "link": result_link(attempt),
        }, language=lang)


def notify_grading_failed(submission) -> None:
    """9.2 'Coding grading failed after retries' to the HR owner: candidate, question, regrade link.

    Called by the runner's grading task (apps.testing.tasks) once retries are exhausted."""
    from apps.core.emails import send_email

    attempt = submission.attempt
    invitation = attempt.invitation
    owner = _hr_owner(invitation)
    if owner is None or not getattr(owner, "email", ""):
        return
    lang = getattr(owner, "preferred_language", "") or None
    from django.utils import translation

    with translation.override(lang or translation.get_language()):
        subject = _("Coding grading failed: %(name)s") % {"name": invitation.org_candidate.name}
        send_email(owner.email, subject, "coding_grading_failed", {
            **_branding(), "candidate_name": invitation.org_candidate.name,
            "question_title": submission.question.title or str(submission.question),
            "assessment_title": attempt.assessment.title, "link": result_link(attempt) + "#coding",
        }, language=lang)


# --------------------------------------------------------------------------- similarity (ACH-07)
def _wrong_pattern(attempt) -> dict[str, tuple]:
    from apps.testing.models import Answer

    return {str(a.question_id): tuple(sorted(str(s) for s in a.selected))
            for a in Answer.objects.filter(attempt=attempt, is_correct=False) if a.selected}


def compare_patterns(a: dict, b: dict) -> tuple[int, float] | None:
    """Identical wrong answers between two attempts. Flag when both have >= 5 wrong answers and identical wrong
    answers make up >= 80% of the larger wrong-answer set. Returns (identical, ratio) or None."""
    if len(a) < SIMILARITY_MIN_WRONG or len(b) < SIMILARITY_MIN_WRONG:
        return None
    identical = sum(1 for qid, sel in a.items() if b.get(qid) == sel)
    ratio = identical / max(len(a), len(b))
    if identical >= SIMILARITY_MIN_WRONG and ratio >= SIMILARITY_RATIO:
        return identical, round(ratio, 3)
    return None


def _add_flag(result, other_attempt, identical: int, ratio: float, wrong_total: int) -> None:
    flags = [f for f in (result.similarity_flags or []) if f.get("attempt_id") != str(other_attempt.pk)]
    flags.append({
        "attempt_id": str(other_attempt.pk), "candidate_name": other_attempt.invitation.org_candidate.name,
        "identical_wrong": identical, "wrong_total": wrong_total, "ratio": ratio,
        "detected_at": timezone.now().isoformat(),
    })
    result.similarity_flags = flags


def check_similarity(attempt) -> list[dict]:
    """Compare this attempt's wrong answers with every other submitted attempt on the same assessment."""
    from apps.testing.models import Attempt, AttemptStatus, Result

    mine = _wrong_pattern(attempt)
    if len(mine) < SIMILARITY_MIN_WRONG:
        return []
    result = Result.objects.get(attempt=attempt)
    others = (Attempt.objects.filter(assessment_id=attempt.assessment_id, status=AttemptStatus.SUBMITTED)
              .exclude(pk=attempt.pk).select_related("invitation__org_candidate"))
    for other in others:
        theirs = _wrong_pattern(other)
        hit = compare_patterns(mine, theirs)
        if not hit:
            continue
        identical, ratio = hit
        _add_flag(result, other, identical, ratio, len(mine))
        other_result = Result.objects.filter(attempt=other).first()
        if other_result is not None:
            _add_flag(other_result, attempt, identical, ratio, len(theirs))
            other_result.save(update_fields=["similarity_flags", "updated_at"])
    result.save(update_fields=["similarity_flags", "updated_at"])
    return result.similarity_flags


# --------------------------------------------------------------------------- public API
def finalize_attempt(attempt, reason: str):
    """Submit an attempt and compute its Result. Safe to call twice: the second call returns the same Result."""
    from apps.assessments.models import InvitationStatus
    from apps.hiring.models import ApplicationStatus
    from apps.testing.models import Attempt, AttemptStatus, Result, SubmitReason

    if reason not in SubmitReason.values:
        reason = SubmitReason.MANUAL
    with transaction.atomic():
        locked = Attempt.objects.select_for_update().get(pk=attempt.pk)
        existing = Result.objects.filter(attempt=locked).first()
        if locked.status == AttemptStatus.SUBMITTED and existing is not None:
            _refresh_caller(attempt, locked)
            return existing

        if locked.status != AttemptStatus.SUBMITTED:
            try:
                from apps.testing.services.runner import flush_coding_drafts
            except ImportError:
                flush_coding_drafts = None
            if flush_coding_drafts is not None:
                try:
                    flush_coding_drafts(locked)
                except Exception:  # noqa: BLE001 — never block a submission on a draft flush
                    log.exception("flush_coding_drafts failed attempt=%s", locked.pk)
            now = timezone.now()
            locked.status = AttemptStatus.SUBMITTED
            locked.submitted_at = min(now, locked.deadline_at) if reason == SubmitReason.TIMEOUT and \
                locked.deadline_at else now
            locked.submit_reason = reason
            locked.save(update_fields=["status", "submitted_at", "submit_reason", "updated_at"])

        locked = Attempt.objects.select_related("assessment", "invitation__org_candidate",
                                                "invitation__application").get(pk=locked.pk)
        graded = _grade(locked)
        result = Result(attempt=locked, verification_id=new_verification_id())
        _apply(result, locked, graded)
        result.save()

        invitation = locked.invitation
        if invitation.status not in (InvitationStatus.SUPERSEDED,) and reason != SubmitReason.SUPERSEDED:
            invitation.status = InvitationStatus.SUBMITTED
            invitation.save(update_fields=["status", "updated_at"])
        application = invitation.application
        if application is not None and reason != SubmitReason.SUPERSEDED and application.status in (
                ApplicationStatus.IN_PROGRESS, ApplicationStatus.ASSESSMENT_SENT):
            application.status = ApplicationStatus.SUBMITTED
            application.status_changed_at = timezone.now()
            application.save(update_fields=["status", "status_changed_at", "updated_at"])
        _update_question_stats(locked, graded)
        _sync_index(invitation)
        try:
            check_similarity(locked)
            result.refresh_from_db()
        except Exception:  # noqa: BLE001 — a flag for HR, never a reason to fail the submission
            log.exception("similarity check failed attempt=%s", locked.pk)
        if reason != SubmitReason.SUPERSEDED:
            result_id = result.pk
            schema = connection.schema_name
            transaction.on_commit(lambda: _notify_safely(result_id, schema))
    _refresh_caller(attempt, locked)
    return result


def _refresh_caller(attempt, locked) -> None:
    for field in ("status", "submitted_at", "submit_reason"):
        setattr(attempt, field, getattr(locked, field))


def _notify_safely(result_id, schema: str | None = None) -> None:
    from django_tenants.utils import schema_context


    try:
        with schema_context(schema or connection.schema_name):
            _notify_in_schema(result_id)
    except Exception:  # noqa: BLE001
        log.exception("result_submitted email failed result=%s", result_id)


def _notify_in_schema(result_id) -> None:
    from apps.testing.models import Result

    if True:
        notify_submitted(Result.objects.select_related("attempt__assessment", "attempt__invitation__org_candidate")
                         .get(pk=result_id))


def recompute_result(attempt):
    """Re-grade a submitted attempt (coding finished, regrade, weight change). Keeps verification id and
    recommendation; a stored PDF is invalidated so the next download reflects the new numbers."""
    from apps.testing.models import Attempt, Result

    with transaction.atomic():
        locked = (Attempt.objects.select_for_update(of=("self",)).select_related(
            "assessment", "invitation__org_candidate", "invitation__application").get(pk=attempt.pk))
        result = Result.objects.select_for_update().filter(attempt=locked).first()
        if result is None:
            if locked.is_open:
                raise ValueError("Attempt is not submitted")
            return finalize_attempt(locked, locked.submit_reason or "manual")
        before = (result.earned_points, result.percentage, result.passed, result.coding_pending)
        graded = _grade(locked)
        _apply(result, locked, graded)
        if before != (result.earned_points, result.percentage, result.passed, result.coding_pending):
            result.pdf_generated_at = None
        result.save()
    _sync_index(locked.invitation)
    return result
