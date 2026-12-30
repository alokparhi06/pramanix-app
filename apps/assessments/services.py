"""Assessment setup, paper editing, approval (freeze) and the question bank (PRD AIG-01..10, COD-03..06, PRC-01).

Views stay thin: every rule that changes data lives here so it can be tested without HTTP.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Max, ProtectedError, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.security import decrypt, encrypt

from .models import (
    Assessment,
    AssessmentProctoring,
    AssessmentQuestion,
    AssessmentStatus,
    CodingLanguage,
    CodingProblem,
    DifficultyProfile,
    ProblemStarterCode,
    ProblemTestCase,
    Purpose,
    Question,
    QuestionMcq,
    QuestionSource,
    QuestionStatus,
    QuestionType,
    Section,
    VerificationStatus,
)

# PRD 8.2 difficulty profiles
PROFILE_MIX = {
    DifficultyProfile.JUNIOR: {"easy": 60, "medium": 30, "hard": 10},
    DifficultyProfile.MID: {"easy": 30, "medium": 50, "hard": 20},
    DifficultyProfile.SENIOR: {"easy": 10, "medium": 50, "hard": 40},
}

# PRD 8.7 limits
MIN_QUESTIONS, MAX_QUESTIONS = 5, 60
MIN_DURATION, MAX_DURATION = 10, 180
MIN_PASS, MAX_PASS = 30, 90
MIN_VALIDITY_H, MAX_VALIDITY_H = 24, 336
MAX_SKILLS = 20
MAX_CODING_PER_SKILL = 10
MIN_VISIBLE_CASES, MIN_HIDDEN_CASES = 2, 5  # COD-03
MAX_SOURCE_BYTES = 64 * 1024  # PRD 8.8
MAX_OPTIONS = 6


class AssessmentError(Exception):
    """A rule was violated; message is user-facing (translated)."""


# ---------------------------------------------------------------- AI bridge (lazy so this app loads without apps.ai)

def start_ai_job(kind: str, target, params: dict | None = None, user=None):
    from apps.ai.jobs import start_job

    return start_job(kind, target, params=params, user=user)


def latest_job(target, kind: str | None = None):
    from apps.ai.models import AiJob

    qs = AiJob.objects.filter(target_id=target.pk)
    if kind:
        qs = qs.filter(kind=kind)
    return qs.order_by("-created_at").first()


def skill_suggestions(prefix: str, limit: int = 10) -> list[str]:
    try:
        from apps.ai.skills import skill_suggestions as ai_suggest
    except ImportError:
        from apps.catalog.models import CatalogSkill

        return list(CatalogSkill.objects.filter(is_active=True, name__istartswith=prefix)
                    .order_by("name").values_list("name", flat=True)[:limit])
    return ai_suggest(prefix, limit)


def canonical_skill(name: str):
    try:
        from apps.ai.skills import canonical_skill as ai_canonical
    except ImportError:
        return name, None
    return ai_canonical(name)


# ---------------------------------------------------------------- setup helpers

def suggest_profile(years, seniority: str = "") -> str:
    """PRD 8.2: Junior up to 2 years, Mid 2 to 6, Senior over 6. Falls back to the JD seniority."""
    if years is not None:
        y = float(years)
        if y <= 2:
            return DifficultyProfile.JUNIOR
        if y <= 6:
            return DifficultyProfile.MID
        return DifficultyProfile.SENIOR
    if seniority in (DifficultyProfile.JUNIOR, DifficultyProfile.MID, DifficultyProfile.SENIOR):
        return seniority
    return DifficultyProfile.MID


def allocate(total: int, weights: list[float]) -> list[int]:
    """Split `total` questions over skills by weight; each skill gets at least one while possible."""
    n = len(weights)
    if n == 0:
        return []
    if total < n:
        return [1 if i < total else 0 for i in range(n)]
    wsum = sum(weights) or n
    raw = [total * (w or 1) / wsum for w in weights]
    out = [max(1, int(r)) for r in raw]
    # hand out the remainder to the largest fractional parts, then trim any excess from the biggest
    order = sorted(range(n), key=lambda i: raw[i] - int(raw[i]), reverse=True)
    i = 0
    while sum(out) < total:
        out[order[i % n]] += 1
        i += 1
    while sum(out) > total:
        j = max(range(n), key=lambda k: out[k])
        out[j] -= 1
    return out


@dataclass
class SkillRow:
    name: str
    mcq: int = 0
    coding: int = 0
    note: str = ""  # e.g. "core", "nice", "on resume"
    tags: list = field(default_factory=list)


def prefill_from_application(app, total: int = 20) -> tuple[list[SkillRow], str]:
    """JD-based setup (AIG-02): skills from JD core/nice, flagged when the resume has them; profile from experience."""
    jd, oc = app.jd, app.org_candidate
    on_resume = {s.skill_name.lower() for s in oc.skills.all()}
    rows, weights = [], []
    for s in jd.skills.all():
        tags = [s.importance]
        if s.skill_name.lower() in on_resume:
            tags.append("resume")
        rows.append(SkillRow(name=s.skill_name, tags=tags))
        weights.append(2.0 * float(s.weight or 1) if s.importance == "core" else float(s.weight or 1))
    if not rows:
        for s in oc.skills.all()[:6]:
            rows.append(SkillRow(name=s.skill_name, tags=["resume"]))
            weights.append(1.0)
    rows, weights = rows[:MAX_SKILLS], weights[:MAX_SKILLS]
    for row, n in zip(rows, allocate(min(total, MAX_QUESTIONS), weights), strict=True):
        row.mcq = n
    return rows, suggest_profile(oc.total_experience_years, jd.seniority)


def prefill_from_candidate(oc, total: int = 15) -> tuple[list[SkillRow], str]:
    """Skill-based setup (6.2): start from the person's known skills; HR edits from the skill master."""
    rows = [SkillRow(name=s.skill_name, tags=["resume"]) for s in oc.skills.all()[:5]]
    for row, n in zip(rows, allocate(total, [1.0] * len(rows)), strict=True):
        row.mcq = n
    return rows, suggest_profile(oc.total_experience_years)


TEST_TYPES = ("mcq", "mixed", "coding")
# skills that map to a coding language Judge0 runs (C#, Java, Python, JavaScript) come first for coding problems
_CODING_HINTS = (".net", "c#", "csharp", "asp.net", "java", "spring", "python", "django", "flask", "javascript",
                 "typescript", "node", "react", "angular", "algorithms", "data structures", "sql", "entity framework")


def _coding_priority(name: str) -> int:
    low = name.lower()
    return next((i for i, h in enumerate(_CODING_HINTS) if h in low), len(_CODING_HINTS))


def apply_test_type(rows: list[SkillRow], test_type: str) -> tuple[list[SkillRow], int]:
    """Prefill the skills table for the chosen test type. Returns (rows, extra minutes suggested for coding).

    mcq    -> MCQ only (unchanged)
    mixed  -> MCQ as prefilled + 1 coding problem on the most code-friendly skill (2 when 4+ skills)
    coding -> coding problems only; MIN_QUESTIONS problems spread over the most code-friendly skills
    """
    if test_type not in TEST_TYPES or test_type == "mcq" or not rows:
        return rows, 0
    ranked = sorted(rows, key=lambda r: _coding_priority(r.name))
    if test_type == "mixed":
        picks = ranked[: 2 if len(rows) >= 4 else 1]
        for r in picks:
            r.coding = 1
            r.mcq = max(r.mcq - 1, 0) if r.mcq > 1 else r.mcq
        return rows, 15 * len(picks)
    for r in rows:
        r.mcq = 0
    friendly = [r for r in ranked if _coding_priority(r.name) < len(_CODING_HINTS)]
    targets = (friendly or ranked)[:3]
    for i in range(MIN_QUESTIONS):
        targets[i % len(targets)].coding += 1
    return [r for r in rows if r.coding], 15 * MIN_QUESTIONS


def parse_skill_rows(names, mcqs, codings) -> tuple[list[SkillRow], list[str]]:
    """Validate the skills table posted by the setup form (AIG-02, PRD 8.7)."""
    errors: list[str] = []
    rows: list[SkillRow] = []
    seen: set[str] = set()
    for i, raw in enumerate(names):
        name = (raw or "").strip()[:100]
        if not name:
            continue
        try:
            mcq = int((mcqs[i] if i < len(mcqs) else "") or 0)
            coding = int((codings[i] if i < len(codings) else "") or 0)
        except (TypeError, ValueError):
            errors.append(_("Question counts must be whole numbers."))
            continue
        if mcq < 0 or coding < 0 or mcq > MAX_QUESTIONS:
            errors.append(_("Question counts must be between 0 and 60."))
            continue
        if coding > MAX_CODING_PER_SKILL:
            errors.append(_("At most %(n)d coding questions per skill.") % {"n": MAX_CODING_PER_SKILL})
            continue
        if mcq + coding == 0:
            errors.append(_("Skill “%(s)s” needs at least one question.") % {"s": name})
            continue
        canonical, _cid = canonical_skill(name)
        key = (canonical or name).lower()
        if key in seen:
            errors.append(_("Skill “%(s)s” is listed twice.") % {"s": name})
            continue
        seen.add(key)
        rows.append(SkillRow(name=canonical or name, mcq=mcq, coding=coding))
    if not rows and not errors:
        errors.append(_("Add at least one skill."))
    if len(rows) > MAX_SKILLS:
        errors.append(_("At most %(n)d skills per assessment.") % {"n": MAX_SKILLS})
    total = sum(r.mcq + r.coding for r in rows)
    if rows and not (MIN_QUESTIONS <= total <= MAX_QUESTIONS):
        errors.append(_("A paper has 5 to 60 questions; this one has %(n)d.") % {"n": total})
    return rows, list(dict.fromkeys(errors))


def skills_json(rows: list[SkillRow]) -> list[dict]:
    out = []
    for r in rows:
        if r.mcq:
            out.append({"name": r.name, "count": r.mcq, "type": "mcq"})
        if r.coding:
            out.append({"name": r.name, "count": r.coding, "type": "coding"})
    return out


def rows_from_json(skills: list[dict]) -> list[SkillRow]:
    by_name: dict[str, SkillRow] = {}
    for s in skills or []:
        row = by_name.setdefault(s["name"].lower(), SkillRow(name=s["name"]))
        if s.get("type") == "coding":
            row.coding += int(s.get("count") or 0)
        else:
            row.mcq += int(s.get("count") or 0)
    return list(by_name.values())


def proctoring_initial() -> dict:
    from apps.org.models import DEFAULT_PROCTORING, OrgSettings

    s = OrgSettings.get_cached()
    data = dict(DEFAULT_PROCTORING)
    data.update({k: v for k, v in (s.proctoring_defaults or {}).items() if k in DEFAULT_PROCTORING})
    if "max_focus_events" not in (s.proctoring_defaults or {}):
        data["max_focus_events"] = s.max_focus_events
    return data


@transaction.atomic
def create_assessment(*, user, cleaned: dict, rows: list[SkillRow], purpose: str, application=None,
                      org_candidate=None, proctoring: dict | None = None, template=None) -> Assessment:
    profile = cleaned["difficulty_profile"]
    mix = (cleaned["mix"] if profile == DifficultyProfile.CUSTOM else dict(PROFILE_MIX[profile]))
    a = Assessment.objects.create(
        title=cleaned["title"], purpose=purpose, status=AssessmentStatus.DRAFT,
        jd=application.jd if application else None, application=application,
        org_candidate=org_candidate or (application.org_candidate if application else None),
        template=template, language=cleaned["language"], skills=skills_json(rows),
        difficulty_profile=profile, difficulty_mix=mix,
        question_count=sum(r.mcq + r.coding for r in rows), coding_count=sum(r.coding for r in rows),
        duration_min=cleaned["duration_min"], pass_threshold=cleaned["pass_threshold"],
        negative_marking=cleaned["negative_marking"], bank_mix_pct=cleaned["bank_mix_pct"],
        ai_instruction=cleaned.get("ai_instruction", ""), created_by=user,
    )
    AssessmentProctoring.objects.create(assessment=a, **(proctoring or proctoring_initial()))
    return a


def begin_generation(assessment: Assessment, user=None):
    """Submit → status generating → start_job("generate_paper") (AIG-03)."""
    assessment.status = AssessmentStatus.GENERATING
    assessment.generation_progress = 0
    assessment.generation_error = ""
    assessment.save(update_fields=["status", "generation_progress", "generation_error", "updated_at"])
    from django.urls import reverse

    return start_ai_job("generate_paper", assessment,
                        params={"assessment_id": str(assessment.pk),
                                "redirect": reverse("assessments:review", args=[assessment.pk])}, user=user)


def generation_state(assessment: Assessment) -> dict:
    """What the S41 screen shows: progress, failed flag and message."""
    job = None
    try:
        job = latest_job(assessment, "generate_paper")
    except Exception:  # noqa: BLE001 - AI app not migrated yet
        job = None
    progress = max(assessment.generation_progress or 0, getattr(job, "progress", 0) or 0)
    failed = bool(assessment.generation_error) or (job is not None and job.status == "failed")
    if assessment.status == AssessmentStatus.REVIEW:
        progress, failed = 100, False
    error = assessment.generation_error or (job.error if job is not None and failed else "")
    return {"job": job, "progress": min(100, progress), "failed": failed, "error": error,
            "done": assessment.status in (AssessmentStatus.REVIEW, AssessmentStatus.APPROVED)}


# ---------------------------------------------------------------- bank

def bank_queryset(*, skill: str = "", qtype: str = "", difficulty: str = "", status: str = "approved", q: str = ""):
    qs = Question.objects.exclude(status=QuestionStatus.DRAFT)
    if status in (QuestionStatus.APPROVED, QuestionStatus.RETIRED):
        qs = qs.filter(status=status)
    if skill:
        qs = qs.filter(skill_name=skill)
    if qtype in QuestionType.values:
        qs = qs.filter(type=qtype)
    if difficulty in ("easy", "medium", "hard"):
        qs = qs.filter(difficulty=difficulty)
    if q:
        qs = qs.filter(Q(text__icontains=q) | Q(title__icontains=q) | Q(skill_name__icontains=q))
    return qs


def preferred_bank_order(qs):
    """Prefer questions answered correctly by 30% to 85% of candidates (PRD 8.2), then unseen ones."""
    items = list(qs)

    def key(qn):
        p = qn.p_value
        if p is None:
            return (1, 0)
        return (0 if 0.30 <= p <= 0.85 else 2, -qn.times_served)

    return sorted(items, key=key)


def build_from_bank(assessment: Assessment, user=None) -> int:
    """AIG-10: AI failed — fill the paper from approved bank questions only. Returns number of items added."""
    mix = assessment.difficulty_mix or PROFILE_MIX.get(assessment.difficulty_profile, PROFILE_MIX["mid"])
    used = set(assessment.items.values_list("question_id", flat=True))
    added = 0
    with transaction.atomic():
        for spec in assessment.skills or []:
            want = int(spec.get("count") or 0)
            qtype_filter = Q(type=QuestionType.CODING) if spec.get("type") == "coding" else ~Q(type=QuestionType.CODING)
            base = (Question.objects.filter(status=QuestionStatus.APPROVED, skill_name=spec["name"])
                    .filter(qtype_filter).exclude(id__in=used))
            per_diff = dict(zip(("easy", "medium", "hard"),
                                allocate(want, [mix.get("easy", 0) + .01, mix.get("medium", 0) + .01,
                                                mix.get("hard", 0) + .01]), strict=True))
            picked: list[Question] = []
            for diff, n in per_diff.items():
                picked += preferred_bank_order(base.filter(difficulty=diff))[:n]
            if len(picked) < want:  # top up with any difficulty
                more = preferred_bank_order(base.exclude(id__in=[p.id for p in picked]))
                picked += more[: want - len(picked)]
            for qn in picked:
                _append_item(assessment, qn, QuestionSource.BANK)
                used.add(qn.id)
                added += 1
        assessment.status = AssessmentStatus.REVIEW
        assessment.generation_error = ""
        assessment.generation_progress = 100
        assessment.save(update_fields=["status", "generation_error", "generation_progress", "updated_at"])
    return added


def _append_item(assessment, question, source) -> AssessmentQuestion:
    section = Section.CODING if question.type == QuestionType.CODING else Section.MCQ
    nxt = (assessment.items.filter(section=section).aggregate(m=Max("sequence"))["m"] or 0) + 1
    return AssessmentQuestion.objects.create(
        assessment=assessment, question=question, section=section, sequence=nxt,
        points=question.default_points, source=source)


# ---------------------------------------------------------------- paper editing (review only)

def ensure_editable(assessment: Assessment) -> None:
    if assessment.status != AssessmentStatus.REVIEW:
        raise AssessmentError(_("This paper is frozen and can no longer be changed."))


def paper_sections(assessment: Assessment) -> list[dict]:
    items = list(assessment.items.select_related("question", "question__coding")
                 .prefetch_related("question__options").order_by("section", "sequence"))
    out = []
    for sec, label in ((Section.MCQ, _("Multiple choice")), (Section.CODING, _("Coding"))):
        sec_items = [i for i in items if i.section == sec]
        out.append({"key": sec, "label": label, "items": sec_items,
                    "points": sum((i.points for i in sec_items), Decimal(0))})
    return out


def clone_question(q: Question, user=None) -> Question:
    """Copy an approved bank question into a new draft so editing it never alters the bank."""
    new = Question.objects.create(
        type=q.type, title=q.title, text=q.text, skill_name=q.skill_name, catalog_skill_id=q.catalog_skill_id,
        difficulty=q.difficulty, explanation=q.explanation, default_points=q.default_points, source=q.source,
        status=QuestionStatus.DRAFT, language=q.language, content_hash="", embedding=q.embedding,
        origin_question=q, created_by=user)
    for o in q.options.all():
        QuestionMcq.objects.create(question=new, position=o.position, text=o.text, is_correct=o.is_correct)
    cp = getattr(q, "coding", None) if q.type == QuestionType.CODING else None
    if cp is not None:
        CodingProblem.objects.create(
            question=new, input_format=cp.input_format, output_format=cp.output_format, constraints=cp.constraints,
            examples=cp.examples, time_limit_ms=cp.time_limit_ms, memory_mb=cp.memory_mb,
            allowed_languages=cp.allowed_languages, reference_language=cp.reference_language,
            reference_solution_enc=cp.reference_solution_enc, verification_status=cp.verification_status,
            verification_attempts=cp.verification_attempts, verified_at=cp.verified_at,
            verification_detail=cp.verification_detail)
        for s in q.starter_codes.all():
            ProblemStarterCode.objects.create(question=new, language=s.language, code=s.code)
        for t in q.test_cases.all():
            ProblemTestCase.objects.create(question=new, visibility=t.visibility, input=t.input,
                                           expected_output=t.expected_output, weight=t.weight,
                                           sequence=t.sequence, explanation=t.explanation)
    return new


def ensure_draft(item: AssessmentQuestion, user=None) -> Question:
    q = item.question
    if q.status == QuestionStatus.DRAFT:
        return q
    new = clone_question(q, user)
    item.question = new
    item.save(update_fields=["question", "updated_at"])
    return new


def _discard_draft(question: Question) -> None:
    if question.pk is None or question.status != QuestionStatus.DRAFT:
        return
    if not Question.objects.filter(pk=question.pk).exists():
        return
    if AssessmentQuestion.objects.filter(question=question).exists():
        return
    try:
        question.delete()
    except ProtectedError:
        pass


def validate_options(qtype: str, options: list[dict]) -> list[str]:
    """AIG-04 rules applied to HR edits: option count, at least one correct, no duplicates."""
    errs = []
    texts = [o["text"].strip() for o in options]
    correct = sum(1 for o in options if o["is_correct"])
    if qtype == QuestionType.TRUE_FALSE and len(options) != 2:
        errs.append(_("A true/false question has exactly two options."))
    elif not (2 <= len(options) <= MAX_OPTIONS):
        errs.append(_("A question has 2 to 6 options."))
    if any(not t for t in texts):
        errs.append(_("Options cannot be empty."))
    if len({t.lower() for t in texts}) != len(texts):
        errs.append(_("Options must be different from each other."))
    if correct == 0:
        errs.append(_("Mark at least one correct answer."))
    if qtype in (QuestionType.MCQ_SINGLE, QuestionType.TRUE_FALSE) and correct > 1:
        errs.append(_("A single-choice question has exactly one correct answer."))
    return errs


@transaction.atomic
def update_mcq(item: AssessmentQuestion, *, text: str, explanation: str, points, difficulty: str,
               qtype: str, options: list[dict], user=None) -> None:
    ensure_editable(item.assessment)
    errs = []
    if not text.strip():
        errs.append(_("Question text is required."))
    if not explanation.strip():
        errs.append(_("An explanation is required."))
    if qtype == QuestionType.CODING or qtype not in QuestionType.values:
        errs.append(_("Unknown question type."))
    errs += validate_options(qtype, options)
    pts = _points(points, errs)
    if difficulty not in ("easy", "medium", "hard"):
        errs.append(_("Unknown difficulty."))
    if errs:
        raise AssessmentError(" ".join(dict.fromkeys(errs)))
    q = ensure_draft(item, user)
    q.text, q.explanation, q.difficulty, q.type = text.strip(), explanation.strip(), difficulty, qtype
    q.default_points = pts
    q.content_hash = ""
    q.save()
    q.options.all().delete()
    for pos, o in enumerate(options, start=1):
        QuestionMcq.objects.create(question=q, position=pos, text=o["text"].strip(), is_correct=o["is_correct"])
    item.points = pts
    item.validation_issues = _ai_issues(q)
    item.save(update_fields=["points", "validation_issues", "updated_at"])


def _ai_issues(q: Question) -> list[str]:
    """Re-run the AIG-04 validator from apps.ai when available; HR-side validation already passed."""
    try:
        from apps.ai.services import validate_mcq
    except ImportError:
        return []
    data = {"type": q.type, "text": q.text, "explanation": q.explanation, "difficulty": q.difficulty,
            "skill": q.skill_name,
            "options": [{"text": o.text, "is_correct": o.is_correct} for o in q.options.all()]}
    try:
        return list(validate_mcq(data) or [])
    except Exception:  # noqa: BLE001 - advisory only
        return []


def _points(value, errs) -> Decimal:
    try:
        pts = Decimal(str(value))
    except Exception:  # noqa: BLE001
        errs.append(_("Points must be a number."))
        return Decimal(1)
    if not (Decimal("0.25") <= pts <= Decimal(100)):
        errs.append(_("Points must be between 0.25 and 100."))
    return pts.quantize(Decimal("0.01"))


def delete_item(item: AssessmentQuestion) -> None:
    ensure_editable(item.assessment)
    q = item.question
    item.delete()
    _resequence(item.assessment, item.section)
    _discard_draft(q)


def move_item(item: AssessmentQuestion, direction: str) -> None:
    ensure_editable(item.assessment)
    siblings = list(item.assessment.items.filter(section=item.section).order_by("sequence", "created_at"))
    idx = next(i for i, s in enumerate(siblings) if s.pk == item.pk)
    j = idx - 1 if direction == "up" else idx + 1
    if 0 <= j < len(siblings):
        siblings[idx], siblings[j] = siblings[j], siblings[idx]
    with transaction.atomic():
        for n, s in enumerate(siblings, start=1):
            if s.sequence != n:
                AssessmentQuestion.objects.filter(pk=s.pk).update(sequence=n)


def _resequence(assessment, section) -> None:
    for n, s in enumerate(assessment.items.filter(section=section).order_by("sequence", "created_at"), start=1):
        if s.sequence != n:
            AssessmentQuestion.objects.filter(pk=s.pk).update(sequence=n)


def add_from_bank(assessment: Assessment, question: Question) -> AssessmentQuestion:
    ensure_editable(assessment)
    if question.status != QuestionStatus.APPROVED:
        raise AssessmentError(_("Only approved bank questions can be added."))
    if assessment.items.filter(question=question).exists():
        raise AssessmentError(_("This question is already in the paper."))
    if assessment.items.count() >= MAX_QUESTIONS:
        raise AssessmentError(_("A paper has at most 60 questions."))
    return _append_item(assessment, question, QuestionSource.BANK)


@transaction.atomic
def replace_from_bank(item: AssessmentQuestion, question: Question) -> AssessmentQuestion:
    assessment = item.assessment
    ensure_editable(assessment)
    if question.status != QuestionStatus.APPROVED:
        raise AssessmentError(_("Only approved bank questions can be used."))
    if assessment.items.filter(question=question).exclude(pk=item.pk).exists():
        raise AssessmentError(_("This question is already in the paper."))
    old_q, seq, old_section = item.question, item.sequence, item.section
    new_section = Section.CODING if question.type == QuestionType.CODING else Section.MCQ
    item.question, item.source, item.points = question, QuestionSource.BANK, question.default_points
    item.validation_issues = []
    item.section = new_section
    if new_section != old_section:
        item.sequence = (assessment.items.filter(section=new_section).aggregate(m=Max("sequence"))["m"] or 0) + 1
    else:
        item.sequence = seq
    item.save()
    if new_section != old_section:
        _resequence(assessment, old_section)
    _discard_draft(old_q)
    return item


def regenerate(item: AssessmentQuestion) -> AssessmentQuestion:
    ensure_editable(item.assessment)
    from apps.ai.services import regenerate_item

    old_q = item.question
    new_item = regenerate_item(item)
    if new_item.question_id != old_q.pk:
        _discard_draft(old_q)
    return new_item


# ---------------------------------------------------------------- coding review (S44, COD-06)

def coding_view_data(q: Question) -> dict:
    cp = q.coding
    try:
        reference = decrypt(cp.reference_solution_enc)
    except Exception:  # noqa: BLE001 - key rotated; show empty, HR can paste a new one
        reference = ""
    starters = {s.language: s.code for s in q.starter_codes.all()}
    return {"problem": cp, "reference": reference, "starters": starters,
            "cases": list(q.test_cases.all().order_by("visibility", "sequence"))}


@transaction.atomic
def update_coding(item: AssessmentQuestion, data: dict, user=None) -> bool:
    """Save S44 edits. Returns True when verification was reset (tests, limits or reference changed)."""
    ensure_editable(item.assessment)
    errs: list[str] = []
    title = (data.get("title") or "").strip()[:300]
    text = (data.get("text") or "").strip()
    if not title:
        errs.append(_("A title is required."))
    if not text:
        errs.append(_("A problem statement is required."))
    try:
        time_ms = int(data.get("time_limit_ms"))
        mem = int(data.get("memory_mb"))
    except (TypeError, ValueError):
        errs.append(_("Limits must be whole numbers."))
        time_ms, mem = 2000, 256
    if not (1000 <= time_ms <= 10000):
        errs.append(_("Time limit must be 1,000 to 10,000 ms."))
    if not (64 <= mem <= 512):
        errs.append(_("Memory limit must be 64 to 512 MB."))
    langs = [lang for lang in data.get("allowed_languages", []) if lang in CodingLanguage.values]
    if not langs:
        errs.append(_("Allow at least one language."))
    ref_lang = data.get("reference_language") or CodingLanguage.PYTHON
    if ref_lang not in CodingLanguage.values:
        errs.append(_("Unknown reference language."))
    reference = data.get("reference_solution") or ""
    if not reference.strip():
        errs.append(_("A reference solution is required."))
    starters = {k: v for k, v in (data.get("starters") or {}).items() if k in CodingLanguage.values}
    for code in [reference, *starters.values()]:
        if len(code.encode("utf-8")) > MAX_SOURCE_BYTES:
            errs.append(_("Source code is limited to 64 KB."))
            break
    cases = []
    for c in data.get("cases", []):
        if c.get("delete"):
            continue
        vis = c.get("visibility") if c.get("visibility") in ("visible", "hidden") else "hidden"
        try:
            w = Decimal(str(c.get("weight") or "1"))
        except Exception:  # noqa: BLE001
            errs.append(_("Weights must be numbers."))
            continue
        if not (Decimal("0.01") <= w <= Decimal(100)):
            errs.append(_("Weights must be between 0.01 and 100."))
            continue
        if not (c.get("expected_output") or "").strip():
            errs.append(_("Every test case needs an expected output."))
            continue
        cases.append({"visibility": vis, "input": c.get("input") or "", "weight": w.quantize(Decimal("0.01")),
                      "expected_output": c.get("expected_output") or "", "explanation": c.get("explanation") or ""})
    vis_n = sum(1 for c in cases if c["visibility"] == "visible")
    hid_n = sum(1 for c in cases if c["visibility"] == "hidden")
    if vis_n < MIN_VISIBLE_CASES or hid_n < MIN_HIDDEN_CASES:
        errs.append(_("At least 2 visible and 5 hidden test cases are required."))
    pts = _points(data.get("points"), errs)
    if errs:
        raise AssessmentError(" ".join(dict.fromkeys(errs)))

    q = ensure_draft(item, user)
    cp = q.coding
    old_ref = ""
    try:
        old_ref = decrypt(cp.reference_solution_enc)
    except Exception:  # noqa: BLE001
        pass
    old_cases = [(t.visibility, t.input, t.expected_output, Decimal(t.weight).quantize(Decimal("0.01")))
                 for t in q.test_cases.all().order_by("visibility", "sequence")]
    new_cases = [(c["visibility"], c["input"], c["expected_output"], c["weight"])
                 for c in sorted(cases, key=lambda c: c["visibility"])]
    changed = (old_ref != reference or cp.reference_language != ref_lang or cp.time_limit_ms != time_ms
               or cp.memory_mb != mem or sorted(old_cases, key=str) != sorted(new_cases, key=str))

    q.title, q.text, q.default_points = title, text, pts
    q.save()
    cp.input_format = data.get("input_format") or ""
    cp.output_format = data.get("output_format") or ""
    cp.constraints = data.get("constraints") or ""
    cp.time_limit_ms, cp.memory_mb, cp.allowed_languages = time_ms, mem, langs
    cp.reference_language = ref_lang
    cp.reference_solution_enc = encrypt(reference)
    if changed:
        cp.verification_status = VerificationStatus.PENDING
        cp.verified_at = None
        cp.verification_detail = {}
    cp.save()
    for lang in CodingLanguage.values:
        code = starters.get(lang)
        if code is None or lang not in langs:
            ProblemStarterCode.objects.filter(question=q, language=lang).delete()
        else:
            ProblemStarterCode.objects.update_or_create(question=q, language=lang, defaults={"code": code})
    if changed:
        q.test_cases.all().delete()
        seq = {"visible": 0, "hidden": 0}
        for c in cases:
            seq[c["visibility"]] += 1
            ProblemTestCase.objects.create(question=q, sequence=seq[c["visibility"]], **c)
    else:  # explanations may still have changed
        for t, c in zip(q.test_cases.all().order_by("visibility", "sequence"),
                        sorted(cases, key=lambda c: c["visibility"]), strict=False):
            if t.explanation != c["explanation"]:
                t.explanation = c["explanation"]
                t.save(update_fields=["explanation", "updated_at"])
    item.points = pts
    item.save(update_fields=["points", "updated_at"])
    return changed


def start_verification(question: Question, user=None, redirect: str = ""):
    cp = question.coding
    cp.verification_status = VerificationStatus.PENDING
    cp.save(update_fields=["verification_status", "updated_at"])
    return start_ai_job("coding_verify", question, params={"question_id": str(question.pk), "redirect": redirect},
                        user=user)


# ---------------------------------------------------------------- approval and freeze (AIG-06, AIG-07, COD-06)

def approval_blockers(assessment: Assessment) -> list[str]:
    out = []
    if assessment.status != AssessmentStatus.REVIEW:
        out.append(_("Only a paper in review can be approved."))
    items = list(assessment.items.select_related("question", "question__coding").prefetch_related("question__options"))
    if len(items) < MIN_QUESTIONS:
        out.append(_("A paper needs at least 5 questions (it has %(n)d).") % {"n": len(items)})
    if len(items) > MAX_QUESTIONS:
        out.append(_("A paper has at most 60 questions."))
    for it in items:
        q = it.question
        if q.type == QuestionType.CODING:
            cp = getattr(q, "coding", None)
            if cp is None or cp.verification_status != VerificationStatus.PASSED:
                out.append(_("Coding question “%(t)s” has not passed verification.") % {"t": q.title or q.text[:40]})
            elif (q.test_cases.filter(visibility="visible").count() < MIN_VISIBLE_CASES
                  or q.test_cases.filter(visibility="hidden").count() < MIN_HIDDEN_CASES):
                out.append(_("Coding question “%(t)s” needs at least 2 visible and 5 hidden test cases.")
                           % {"t": q.title or q.text[:40]})
        elif not any(o.is_correct for o in q.options.all()):
            out.append(_("Question %(n)d has no correct answer.") % {"n": it.sequence})
    return out


def snapshot(item: AssessmentQuestion) -> dict:
    q = item.question
    snap = {
        "question_id": str(q.pk), "type": q.type, "title": q.title, "text": q.text,
        "skill": q.skill_name, "skill_name": q.skill_name,
        "difficulty": q.difficulty, "explanation": q.explanation, "points": str(item.points),
        "section": item.section, "sequence": item.sequence, "source": item.source, "language": q.language,
        "options": [{"id": str(o.pk), "position": o.position, "text": o.text, "is_correct": o.is_correct}
                    for o in q.options.all()],
    }
    if q.type == QuestionType.CODING:
        cp = q.coding
        snap["allowed_languages"] = cp.allowed_languages
        snap["limits"] = {"time_limit_ms": cp.time_limit_ms, "memory_mb": cp.memory_mb}
        snap["coding"] = {
            "input_format": cp.input_format, "output_format": cp.output_format, "constraints": cp.constraints,
            "examples": cp.examples, "time_limit_ms": cp.time_limit_ms, "memory_mb": cp.memory_mb,
            "allowed_languages": cp.allowed_languages,
            "starter_codes": {s.language: s.code for s in q.starter_codes.all()},
            "test_cases": [{"id": str(t.pk), "visibility": t.visibility, "weight": str(t.weight),
                            "sequence": t.sequence} for t in q.test_cases.all()],
        }
    return snap


@transaction.atomic
def approve(assessment: Assessment, user) -> None:
    assessment = Assessment.objects.select_for_update().get(pk=assessment.pk)
    blockers = approval_blockers(assessment)
    if blockers:
        raise AssessmentError(" ".join(blockers))
    now = timezone.now()
    items = assessment.items.select_related("question", "question__coding").prefetch_related(
        "question__options", "question__starter_codes", "question__test_cases")
    for it in items:
        it.snapshot = snapshot(it)
        it.save(update_fields=["snapshot", "updated_at"])
        q = it.question
        if q.status == QuestionStatus.DRAFT:
            q.status = QuestionStatus.APPROVED
            q.approved_at = now
            q.save(update_fields=["status", "approved_at", "updated_at"])
    assessment.status = AssessmentStatus.APPROVED
    assessment.approved_by = user
    assessment.approved_at = now
    assessment.question_count = assessment.items.count()
    assessment.coding_count = assessment.items.filter(section=Section.CODING).count()
    assessment.save(update_fields=["status", "approved_by", "approved_at", "question_count", "coding_count",
                                   "updated_at"])


@transaction.atomic
def duplicate(assessment: Assessment, user) -> Assessment:
    """'Duplicate as new': same settings and questions, back in review, proctoring unfrozen."""
    new = Assessment.objects.create(
        title=(_("Copy of %(t)s") % {"t": assessment.title})[:300], purpose=assessment.purpose,
        status=AssessmentStatus.REVIEW, jd=assessment.jd, application=assessment.application,
        org_candidate=assessment.org_candidate, template=assessment if assessment.purpose == Purpose.TEMPLATE else None,
        language=assessment.language, skills=assessment.skills, difficulty_profile=assessment.difficulty_profile,
        difficulty_mix=assessment.difficulty_mix, question_count=assessment.question_count,
        coding_count=assessment.coding_count, duration_min=assessment.duration_min,
        pass_threshold=assessment.pass_threshold, negative_marking=assessment.negative_marking,
        bank_mix_pct=assessment.bank_mix_pct, ai_instruction=assessment.ai_instruction,
        generation_progress=100, created_by=user)
    for it in assessment.items.select_related("question").order_by("section", "sequence"):
        q = it.question
        if q.status == QuestionStatus.RETIRED:
            continue
        AssessmentQuestion.objects.create(assessment=new, question=q, section=it.section, sequence=it.sequence,
                                          points=it.points, time_limit_sec=it.time_limit_sec,
                                          source=QuestionSource.BANK if q.status == QuestionStatus.APPROVED
                                          else it.source)
    for sec in (Section.MCQ, Section.CODING):
        _resequence(new, sec)
    old = getattr(assessment, "proctoring", None)
    AssessmentProctoring.objects.create(assessment=new, **(old.as_dict() if old else proctoring_initial()))
    return new


def set_question_status(question: Question, status: str) -> None:
    """S14: Org Admin retires or restores a bank question (Approved → Retired)."""
    if question.status == QuestionStatus.DRAFT:
        raise AssessmentError(_("Draft questions are not in the bank yet."))
    if status == QuestionStatus.RETIRED:
        question.status, question.retired_at = QuestionStatus.RETIRED, timezone.now()
    elif status == QuestionStatus.APPROVED:
        question.status, question.retired_at = QuestionStatus.APPROVED, None
    else:
        raise AssessmentError(_("Unknown status."))
    question.save(update_fields=["status", "retired_at", "updated_at"])


def visible_assessments(user, qs=None):
    """ORG-04 applied to assessments: HR limited to own candidates sees papers for those people or their own."""
    from apps.org.models import OrgSettings

    qs = qs if qs is not None else Assessment.objects.all()
    if user.is_org_admin or OrgSettings.get_cached().hr_sees_all_candidates:
        return qs
    return qs.filter(Q(org_candidate__isnull=True) | Q(org_candidate__owner=user) | Q(created_by=user))


def can_see_assessment(user, assessment) -> bool:
    return visible_assessments(user, Assessment.objects.filter(pk=assessment.pk)).exists()
