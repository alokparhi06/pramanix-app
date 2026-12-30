"""AI-backed domain services (run inside the current tenant schema).

JD-02 extract_jd · CAN-03 parse_resume · CAN-04 / PRD 8.1 compute_match · AIG-02..04, AIG-07, AIG-10 generate_paper ·
AIG-05 regenerate_item · COD-04 generate_coding_question · COD-05 verify_coding · AIG-04 validate_mcq.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from . import fake
from .judge0 import Judge0Error, clamp_limits, run_cases
from .provider import AiError, complete_json, cosine, embed
from .skills import canonical_skill, skill_key

log = logging.getLogger(__name__)

NEAR_DUPLICATE_COSINE = 0.92
MAX_REGENERATIONS = 3
MCQ_POINTS = Decimal("1")
CODING_POINTS = Decimal("10")
BANK_REPEAT_DAYS = 90
P_VALUE_RANGE = (0.30, 0.85)
MCQ_TYPES = ("mcq_single", "mcq_multi", "true_false")
CODING_LANGUAGES = ("csharp", "java", "python", "javascript")

PROFILE_MIX = {
    "junior": {"easy": 60, "medium": 30, "hard": 10},
    "mid": {"easy": 30, "medium": 50, "hard": 20},
    "senior": {"easy": 10, "medium": 50, "hard": 40},
}
EXPECTED_YEARS = {"junior": 1, "mid": 3, "senior": 5}
DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}

ISSUE_LABELS = {
    "missing_text": gettext_lazy("Question text is missing."),
    "bad_type": gettext_lazy("Unknown question type."),
    "option_count": gettext_lazy("Wrong number of options for this question type."),
    "empty_option": gettext_lazy("An option is empty."),
    "no_correct": gettext_lazy("No correct answer is marked."),
    "too_many_correct": gettext_lazy("A single-choice question must have exactly one correct answer."),
    "multi_too_few_correct": gettext_lazy("A multiple-choice question needs at least two correct answers."),
    "all_correct": gettext_lazy("Not every option can be correct."),
    "duplicate_options": gettext_lazy("Two options have the same text."),
    "missing_explanation": gettext_lazy("The explanation is missing."),
    "near_duplicate": gettext_lazy("Too similar to another question in the paper or bank."),
}


# ============================================================================================ helpers
def suggest_profile(years) -> str:
    """PRD 8.2: Junior up to 2 years, Mid 2 to 6, Senior over 6."""
    try:
        y = float(years)
    except (TypeError, ValueError):
        return "mid"
    if y <= 2:
        return "junior"
    if y <= 6:
        return "mid"
    return "senior"


def difficulty_mix_for(assessment) -> dict:
    mix = assessment.difficulty_mix or {}
    if assessment.difficulty_profile == "custom" or mix:
        clean = {k: max(0, int(mix.get(k, 0) or 0)) for k in ("easy", "medium", "hard")}
        if sum(clean.values()) > 0:
            return clean
    return dict(PROFILE_MIX.get(assessment.difficulty_profile, PROFILE_MIX["mid"]))


def allocate(total: int, mix: dict) -> dict:
    """Largest-remainder split of `total` by the percentages in `mix` (keys easy/medium/hard)."""
    weights = {k: max(0, float(mix.get(k, 0) or 0)) for k in ("easy", "medium", "hard")}
    s = sum(weights.values()) or 1.0
    raw = {k: total * w / s for k, w in weights.items()}
    out = {k: int(math.floor(v)) for k, v in raw.items()}
    rest = total - sum(out.values())
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), DIFFICULTY_ORDER[k]))[:rest]:
        out[k] += 1
    return out


def normalise_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", str(text or "").lower())).strip()


def content_hash(text: str, correct: list[str] | None = None) -> str:
    basis = normalise_text(text)
    if correct:
        basis += "||" + "|".join(sorted(normalise_text(c) for c in correct))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _embed_text(text: str, correct: list[str]) -> str:
    return f"{text}\n" + "\n".join(correct)


def _dec(value, places: str = "0.1", lo: float | None = None, hi: float | None = None):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v):
        return None
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return Decimal(str(v)).quantize(Decimal(places))


def _lang_default() -> str:
    try:
        from apps.org.models import OrgSettings

        return OrgSettings.get_cached().default_language or "en"
    except Exception:
        return "en"


# ============================================================================================ JD-02
def extract_jd(jd) -> None:
    """Fill jd.skills (core/nice, weight, expected_years), seniority and embedding. Raises AiError on failure."""
    from apps.hiring.models import Importance, JdSkill

    jd.extraction_status = "pending"
    jd.save(update_fields=["extraction_status", "updated_at"])
    try:
        data = complete_json("jd_extract", {
            "title": jd.title, "text": (jd.description_text or "")[:20000],
            "experience_min": jd.experience_min, "experience_max": jd.experience_max,
        }, tier="nano", language=_lang_default(), related=jd)
    except AiError:
        jd.extraction_status = "failed"
        jd.save(update_fields=["extraction_status", "updated_at"])
        raise

    merged: dict[str, dict] = {}
    for raw in data.get("skills") or []:
        if not isinstance(raw, dict):
            continue
        name, cid = canonical_skill(str(raw.get("name") or ""))
        if not name:
            continue
        importance = str(raw.get("importance") or "core").lower()
        importance = Importance.NICE if importance.startswith("nice") or importance in ("optional", "preferred") \
            else Importance.CORE
        rec = {"skill_name": name, "catalog_skill_id": cid, "importance": importance,
               "weight": _dec(raw.get("weight", 1) or 1, "0.01", 0.1, 5) or Decimal("1"),
               "expected_years": _dec(raw.get("expected_years"), "0.1", 0, 30)}
        prev = merged.get(name.lower())
        if prev:
            if importance == Importance.CORE:
                prev["importance"] = Importance.CORE
            prev["weight"] = max(prev["weight"], rec["weight"])
            prev["expected_years"] = prev["expected_years"] or rec["expected_years"]
        else:
            merged[name.lower()] = rec
        if len(merged) >= 40:
            break

    seniority = str(data.get("seniority") or "").lower()
    if seniority not in ("junior", "mid", "senior"):
        seniority = suggest_profile(jd.experience_max if float(jd.experience_max or 0) <= 2 else jd.experience_min
                                    if float(jd.experience_min or 0) > 6 else 4)
    vector = embed([f"{jd.title}\n{jd.description_text}"], related=jd)[0]

    with transaction.atomic():
        if merged:
            jd.skills.all().delete()
            JdSkill.objects.bulk_create([JdSkill(jd=jd, **rec) for rec in merged.values()])
        jd.seniority = seniority
        jd.embedding = vector
        jd.extraction_status = "done"
        jd.save(update_fields=["seniority", "embedding", "extraction_status", "updated_at"])


# ============================================================================================ CAN-03
def _resume_text(oc) -> str:
    if oc.resume_text:
        return oc.resume_text
    if not oc.resume_path:
        return ""
    from django.core.files.storage import default_storage

    from .textextract import extract_text

    with default_storage.open(oc.resume_path, "rb") as fh:
        data = fh.read()
    text = extract_text(oc.resume_filename or oc.resume_path, data)
    oc.resume_text = text
    oc.save(update_fields=["resume_text", "updated_at"])
    return text


def _role(r: dict) -> dict:
    """UI shape for a role: {title, company, from, to, years}."""
    return {"title": str(r.get("title") or "")[:200], "company": str(r.get("company") or "")[:200],
            "from": str(r.get("from") or r.get("start") or "")[:40], "to": str(r.get("to") or r.get("end") or "")[:40],
            "years": r.get("years")}


def parse_resume(oc) -> None:
    """Fill parsed data, AI skills with years, experience, title and embedding (HR-edited skills are kept)."""
    from apps.hiring.models import CandidateSkill, ParseStatus, SkillSource

    from .textextract import ExtractError

    oc.parse_status = ParseStatus.PENDING
    oc.save(update_fields=["parse_status", "updated_at"])
    try:
        text = _resume_text(oc)
        if not text.strip():
            raise AiError(_("There is no resume text to read."))
        data = complete_json("resume_parse", {"text": text[:20000]}, tier="nano", language=_lang_default(),
                             related=oc)
    except (AiError, ExtractError, OSError) as exc:
        oc.parse_status = ParseStatus.FAILED
        oc.parse_error = str(exc)[:500]
        oc.save(update_fields=["parse_status", "parse_error", "updated_at"])
        if isinstance(exc, AiError):
            raise
        raise AiError(str(exc)) from exc

    total = _dec(data.get("total_experience_years"), "0.1", 0, 60)
    skills: dict[str, dict] = {}
    for raw in data.get("skills") or []:
        if isinstance(raw, str):
            raw = {"name": raw}
        if not isinstance(raw, dict):
            continue
        name, cid = canonical_skill(str(raw.get("name") or ""))
        if not name:
            continue
        years = _dec(raw.get("years"), "0.1", 0, 60)
        if years is not None and total is not None:
            years = min(years, total)
        prev = skills.get(name.lower())
        if prev is None or (years or 0) > (prev["years"] or 0):
            skills[name.lower()] = {"skill_name": name, "catalog_skill_id": cid, "years": years}
        if len(skills) >= 60:
            break

    def _s(key, limit):
        return str(data.get(key) or "").strip()[:limit]

    vector = embed([text], related=oc)[0]
    with transaction.atomic():
        hr_names = {n.lower() for n in oc.skills.filter(source=SkillSource.HR).values_list("skill_name", flat=True)}
        oc.skills.filter(source=SkillSource.AI).delete()
        CandidateSkill.objects.bulk_create([
            CandidateSkill(org_candidate=oc, source=SkillSource.AI, **rec)
            for key, rec in skills.items() if key not in hr_names
        ])
        if not oc.phone and _s("phone", 40):
            oc.phone = _s("phone", 40)
        if not oc.location and _s("location", 120):
            oc.location = _s("location", 120)
        if _s("current_title", 200):
            oc.current_title = _s("current_title", 200)
        if total is not None:
            oc.total_experience_years = total
        oc.parsed = {
            "name": _s("name", 200), "email": _s("email", 254), "phone": _s("phone", 40),
            "summary": _s("summary", 2000),
            "roles": [_role(r) for r in (data.get("roles") or []) if isinstance(r, dict)][:20],
            "education": [e for e in (data.get("education") or []) if isinstance(e, (dict, str))][:10],
            "certifications": [str(c)[:200] for c in (data.get("certifications") or []) if c][:20],
        }
        oc.embedding = vector
        oc.parse_status = ParseStatus.PARSED
        oc.parse_error = ""
        oc.save()


# ============================================================================================ CAN-04 / PRD 8.1
def _f(v) -> float | None:
    return None if v is None else float(v)


def match_breakdown(jd_skills: list[dict], candidate_skills: list[dict], *, experience_years, experience_min,
                    experience_max, seniority: str, similarity: float) -> dict:
    """Pure PRD 8.1 computation.

    jd_skills: [{"name", "importance": core|nice, "weight", "expected_years"|None, "catalog_skill_id"?}]
    candidate_skills: [{"name", "years"|None, "catalog_skill_id"?}]

    core 50: weighted share of core skills found · nice 15: share of nice skills found · experience 15: full in range,
    linear to 0 at 3 years outside · depth 10: weighted mean of min(1, years/expected) over found core skills
    (expected = skill's expected_years, else Junior 1 / Mid 3 / Senior 5; unknown years count 0.5) ·
    semantic 10: cosine similarity clamped to 0..1. A found skill with fewer years than expected is "partial".
    With no skills on the JD both coverage parts are 0; when only one importance group is empty it scores full.
    """
    by_name: dict[str, dict] = {}
    by_id: dict[str, dict] = {}
    for cs in candidate_skills:
        by_name[skill_key(cs["name"])] = cs
        if cs.get("catalog_skill_id"):
            by_id[str(cs["catalog_skill_id"])] = cs
    default_expected = EXPECTED_YEARS.get(seniority or "mid", 3)

    details, matched, partial, missing = [], [], [], []
    core_w = core_found_w = 0.0
    nice_n = nice_found = 0
    depth_w = depth_sum = 0.0
    for js in jd_skills:
        cand = by_name.get(skill_key(js["name"]))
        if cand is None and js.get("catalog_skill_id"):
            cand = by_id.get(str(js["catalog_skill_id"]))
        expected = _f(js.get("expected_years"))
        expected = default_expected if expected is None else expected
        years = _f(cand.get("years")) if cand else None
        if cand is None:
            status = "missing"
            missing.append(js["name"])
        elif years is not None and years < expected:
            status = "partial"
            partial.append(js["name"])
        else:
            status = "matched"
            matched.append(js["name"])
        weight = max(0.0, _f(js.get("weight")) or 1.0)
        if js.get("importance", "core") == "core":
            core_w += weight
            if cand is not None:
                core_found_w += weight
                ratio = 0.5 if years is None else (1.0 if expected <= 0 else min(1.0, years / expected))
                depth_w += weight
                depth_sum += weight * ratio
        else:
            nice_n += 1
            nice_found += 1 if cand is not None else 0
        details.append({"skill": js["name"], "importance": js.get("importance", "core"), "weight": weight,
                        "expected_years": expected, "years": years, "status": status})

    has_skills = bool(jd_skills)
    core = 50.0 * (core_found_w / core_w) if core_w else (50.0 if has_skills and nice_n else 0.0)
    nice = 15.0 * (nice_found / nice_n) if nice_n else (15.0 if has_skills else 0.0)

    lo, hi = _f(experience_min) or 0.0, _f(experience_max)
    hi = lo if hi is None else hi
    y = _f(experience_years)
    if y is None:
        experience = 0.0
    elif lo <= y <= hi:
        experience = 15.0
    else:
        gap = (lo - y) if y < lo else (y - hi)
        experience = 15.0 * max(0.0, 1.0 - gap / 3.0)

    depth = 10.0 * (depth_sum / depth_w) if depth_w else 0.0
    sim = max(0.0, min(1.0, float(similarity or 0.0)))
    semantic = 10.0 * sim
    parts = {"core": round(core, 1), "nice": round(nice, 1), "experience": round(experience, 1),
             "depth": round(depth, 1), "semantic": round(semantic, 1)}
    score = int(round(max(0.0, min(100.0, core + nice + experience + depth + semantic))))
    return {"score": score, "parts": parts, "matched": matched, "partial": partial, "missing": missing,
            "details": details, "experience_years": y, "similarity": round(sim, 4)}


def compute_match(app) -> None:
    """Compute the match score for one application in code (never by the AI) and store it."""
    from apps.hiring.models import ApplicationStatus, ParseStatus

    jd, oc = app.jd, app.org_candidate
    jd_skills = [{"name": s.skill_name, "importance": s.importance, "weight": s.weight,
                  "expected_years": s.expected_years, "catalog_skill_id": s.catalog_skill_id}
                 for s in jd.skills.all()]
    cand_skills = [{"name": s.skill_name, "years": s.years, "catalog_skill_id": s.catalog_skill_id}
                   for s in oc.skills.all()]
    seniority = jd.seniority or suggest_profile(jd.experience_max)
    result = match_breakdown(jd_skills, cand_skills, experience_years=oc.total_experience_years,
                             experience_min=jd.experience_min, experience_max=jd.experience_max,
                             seniority=seniority, similarity=cosine(jd.embedding, oc.embedding))
    score = result.pop("score")
    result["computed_at"] = timezone.now().isoformat()
    app.match_score = score
    app.match_breakdown = result
    fields = ["match_score", "match_breakdown", "updated_at"]
    if app.status == ApplicationStatus.ADDED and oc.parse_status == ParseStatus.PARSED:
        app.status = ApplicationStatus.SCANNED
        app.status_changed_at = timezone.now()
        fields += ["status", "status_changed_at"]
    app.save(update_fields=fields)


# ============================================================================================ AIG-04
def validate_mcq(data: dict) -> list[str]:
    """Issue codes for a choice question dict {type, text, options: [{text, is_correct}], explanation}."""
    issues: list[str] = []
    qtype = data.get("type")
    if qtype not in MCQ_TYPES:
        issues.append("bad_type")
    if not str(data.get("text") or "").strip():
        issues.append("missing_text")
    options = data.get("options") or []
    if not isinstance(options, list):
        options = []
    n = len(options)
    if (qtype == "true_false" and n != 2) or (qtype in ("mcq_single", "mcq_multi") and not 4 <= n <= 6):
        issues.append("option_count")
    texts = [str((o or {}).get("text") or "").strip() for o in options if isinstance(o, dict)]
    if any(not t for t in texts) or len(texts) != n:
        issues.append("empty_option")
    correct = sum(1 for o in options if isinstance(o, dict) and o.get("is_correct") is True)
    if correct == 0:
        issues.append("no_correct")
    elif qtype in ("mcq_single", "true_false") and correct > 1:
        issues.append("too_many_correct")
    elif qtype == "mcq_multi":
        if correct < 2:
            issues.append("multi_too_few_correct")
        elif correct == n:
            issues.append("all_correct")
    norm = [normalise_text(t) for t in texts if t]
    if len(set(norm)) != len(norm):
        issues.append("duplicate_options")
    if not str(data.get("explanation") or "").strip():
        issues.append("missing_explanation")
    return issues


def _clean_mcq(raw: dict, qtype: str) -> dict:
    options = []
    for o in raw.get("options") or []:
        if isinstance(o, str):
            o = {"text": o, "is_correct": False}
        if isinstance(o, dict):
            options.append({"text": str(o.get("text") or "").strip()[:1000],
                            "is_correct": o.get("is_correct") in (True, "true", "True", 1)})
    return {"type": raw.get("type") if raw.get("type") in MCQ_TYPES else qtype,
            "text": str(raw.get("text") or "").strip()[:4000], "options": options,
            "explanation": str(raw.get("explanation") or "").strip()[:4000]}


@dataclass
class _DupIndex:
    """Content hashes and embeddings of questions already in the paper or bank (near-duplicate check)."""

    hashes: set = field(default_factory=set)
    vectors: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    bank_loaded: set = field(default_factory=set)

    def add(self, h: str, vec, text: str) -> None:
        self.hashes.add(h)
        if vec:
            self.vectors.append(vec)
        self.texts.append(text)

    def is_duplicate(self, h: str, vec) -> bool:
        if h in self.hashes:
            return True
        return bool(vec) and any(cosine(vec, v) > NEAR_DUPLICATE_COSINE for v in self.vectors)

    def load_bank(self, skill: str, exclude_ids=()) -> None:
        from apps.assessments.models import Question, QuestionStatus

        key = skill_key(skill)
        if key in self.bank_loaded:
            return
        self.bank_loaded.add(key)
        rows = (Question.objects.filter(skill_name__iexact=skill, status=QuestionStatus.APPROVED)
                .exclude(id__in=list(exclude_ids)).values_list("content_hash", "embedding")[:1000])
        for h, vec in rows:
            if h:
                self.hashes.add(h)
            if vec:
                self.vectors.append(list(vec))


def _correct_texts(q) -> list[str]:
    return [o.text for o in q.options.all() if o.is_correct]


def _paper_index(assessment, exclude_item=None) -> _DupIndex:
    idx = _DupIndex()
    items = assessment.items.select_related("question").prefetch_related("question__options")
    for it in items:
        if exclude_item is not None and it.pk == exclude_item.pk:
            continue
        q = it.question
        correct = _correct_texts(q)
        h = q.content_hash or content_hash(q.title or q.text, correct)
        idx.add(h, list(q.embedding) if q.embedding else None, q.title or q.text)
    return idx


def _create_mcq(assessment, skill: str, cid, difficulty: str, q: dict, h: str, vec):
    from apps.assessments.models import Question, QuestionMcq, QuestionSource, QuestionStatus

    question = Question.objects.create(
        type=q["type"], text=q["text"], skill_name=skill, catalog_skill_id=cid, difficulty=difficulty,
        explanation=q["explanation"], default_points=MCQ_POINTS, source=QuestionSource.AI,
        status=QuestionStatus.DRAFT, language=assessment.language or "en", content_hash=h, embedding=vec or None,
        created_by=assessment.created_by,
    )
    QuestionMcq.objects.bulk_create([
        QuestionMcq(question=question, position=i + 1, text=o["text"], is_correct=o["is_correct"])
        for i, o in enumerate(q["options"])
    ])
    return question


def _context_text(assessment) -> str:
    jd = assessment.jd
    if jd is None:
        return _("General skills assessment")
    return f"{jd.title}. {(jd.description_text or '')[:600]}"


def _draft_mcqs(assessment, skill: str, qtype: str, difficulty: str, n: int, idx: _DupIndex, *,
                feature: str = "mcq_generate", original: str = "") -> list[dict]:
    """Ask the AI for n valid, non-duplicate questions; regenerate failures up to 3 times (AIG-04)."""
    accepted: list[dict] = []
    for round_no in range(1 + MAX_REGENERATIONS):
        need = n - len(accepted)
        if need <= 0:
            break
        data = complete_json(feature, {
            "skill": skill, "difficulty": difficulty, "type": qtype, "count": need,
            "context": _context_text(assessment), "instruction": assessment.ai_instruction or "-",
            "avoid": idx.texts[-40:], "original": original,
            "seed": f"{assessment.pk}:{skill}:{qtype}:{difficulty}:{round_no}:{len(idx.texts)}",
        }, tier="gen", language=assessment.language or "en", related=assessment, user=assessment.created_by)
        cands = [_clean_mcq(raw, qtype) for raw in (data.get("questions") or []) if isinstance(raw, dict)][:need]
        valid = [c for c in cands if not validate_mcq(c)]
        if not valid:
            continue
        vectors = embed([_embed_text(c["text"], [o["text"] for o in c["options"] if o["is_correct"]])
                         for c in valid], related=assessment)
        for c, vec in zip(valid, vectors, strict=False):
            correct = [o["text"] for o in c["options"] if o["is_correct"]]
            h = content_hash(c["text"], correct)
            if idx.is_duplicate(h, vec):
                continue
            idx.add(h, vec, c["text"])
            accepted.append({**c, "hash": h, "vector": vec})
    return accepted


# ============================================================================================ AIG-03 generation
@dataclass
class _Slot:
    skill: str
    catalog_id: object
    section: str  # mcq | coding
    qtype: str
    difficulty: str
    order: int
    bank: bool = False


def _skill_entries(assessment) -> list[dict]:
    entries = []
    for s in assessment.skills or []:
        if isinstance(s, str):
            s = {"name": s}
        name = str(s.get("name") or "").strip()
        if not name:
            continue
        entries.append({"name": name, "count": max(0, int(s.get("count") or 0)),
                        "type": "coding" if s.get("type") == "coding" else "mcq",
                        "question_type": s.get("question_type")})
    if not entries and assessment.jd_id:
        names = list(assessment.jd.skills.order_by("importance", "skill_name").values_list("skill_name", flat=True))
        entries = [{"name": n, "count": 0, "type": "mcq", "question_type": None} for n in names[:8]]
    return entries


def plan_slots(assessment) -> list[_Slot]:
    """Expand the setup into question slots with difficulty (PRD 8.2 mix) and bank preference (bank_mix_pct)."""
    entries = _skill_entries(assessment)
    if not entries:
        raise ValueError(_("Add at least one skill before generating questions."))
    mcq_entries = [e for e in entries if e["type"] == "mcq"]
    coding_entries = [e for e in entries if e["type"] == "coding"]
    total_coding = sum(e["count"] or 1 for e in coding_entries) if coding_entries else int(assessment.coding_count or 0)
    if mcq_entries and not any(e["count"] for e in mcq_entries):
        remaining = max(0, int(assessment.question_count or 0) - total_coding)
        for i, e in enumerate(mcq_entries):
            e["count"] = remaining // len(mcq_entries) + (1 if i < remaining % len(mcq_entries) else 0)
    canon = {}
    for e in entries:
        canon[e["name"]] = canonical_skill(e["name"])

    # MCQ slots interleaved across skills, then sorted difficulty list laid over them (even spread per skill)
    queues = [[(e, j) for j in range(e["count"])] for e in mcq_entries]
    interleaved = []
    while any(queues):
        for q in queues:
            if q:
                interleaved.append(q.pop(0))
    interleaved = interleaved[:60]
    counts = allocate(len(interleaved), difficulty_mix_for(assessment))
    diffs = ["easy"] * counts["easy"] + ["medium"] * counts["medium"] + ["hard"] * counts["hard"]
    slots: list[_Slot] = []
    for order, ((e, j), diff) in enumerate(zip(interleaved, diffs, strict=False)):
        qtype = e["question_type"] if e["question_type"] in MCQ_TYPES else (
            "mcq_multi" if j % 6 == 4 else "true_false" if j % 6 == 5 else "mcq_single")
        name, cid = canon[e["name"]]
        slots.append(_Slot(name, cid, "mcq", qtype, diff, order))

    profile = assessment.difficulty_profile
    if profile in ("junior", "mid", "senior"):
        coding_diff = {"junior": "easy", "mid": "medium", "senior": "hard"}[profile]
    else:
        mix = difficulty_mix_for(assessment)
        coding_diff = max(("easy", "medium", "hard"), key=lambda k: (mix.get(k, 0), DIFFICULTY_ORDER[k]))
    coding_names = ([e["name"] for e in coding_entries for _ in range(e["count"] or 1)] if coding_entries
                    else [mcq_entries[i % len(mcq_entries)]["name"] for i in range(total_coding)] if mcq_entries
                    else [])
    for i, raw_name in enumerate(coding_names[:10]):
        name, cid = canon[raw_name]
        slots.append(_Slot(name, cid, "coding", "coding", coding_diff, 1000 + i))

    pct = max(0, min(100, int(assessment.bank_mix_pct or 0)))
    for section in ("mcq", "coding"):
        sec = [s for s in slots if s.section == section]
        for i, s in enumerate(sec):
            s.bank = math.floor((i + 1) * pct / 100) > math.floor(i * pct / 100)
    return slots


def recently_served_question_ids(assessment, days: int = BANK_REPEAT_DAYS) -> set:
    """Bank questions served to this assessment's candidate in the last `days` days (AIG-07)."""
    from apps.assessments.models import Question
    from apps.testing.models import AttemptQuestion

    oc_id = assessment.org_candidate_id
    if oc_id is None and assessment.application_id:
        oc_id = assessment.application.org_candidate_id
    if oc_id is None:
        return set()
    cutoff = timezone.now() - timedelta(days=days)
    ids = set(AttemptQuestion.objects.filter(attempt__invitation__org_candidate_id=oc_id,
                                             attempt__started_at__gte=cutoff).values_list("question_id", flat=True))
    if ids:
        ids |= {o for o in Question.objects.filter(id__in=ids).values_list("origin_question_id", flat=True) if o}
    return ids


def _bank_rank(q, salt: str):
    p = q.p_value
    bucket = 0 if (p is not None and P_VALUE_RANGE[0] <= p <= P_VALUE_RANGE[1]) else (1 if p is None else 2)
    tie = hashlib.sha256(f"{salt}:{q.pk}".encode()).hexdigest()
    return bucket, q.times_served, tie


def _pick_bank(slot: _Slot, exclude: set, idx: _DupIndex, salt: str, relax: bool):
    from apps.assessments.models import Question, QuestionStatus

    base = Question.objects.filter(status=QuestionStatus.APPROVED, skill_name__iexact=slot.skill)
    base = base.filter(type="coding") if slot.section == "coding" else base.filter(type__in=MCQ_TYPES)
    tiers = [base.filter(type=slot.qtype, difficulty=slot.difficulty)] if slot.section == "mcq" else \
        [base.filter(difficulty=slot.difficulty)]
    if relax:
        tiers += [base.filter(difficulty=slot.difficulty), base]
    for qs in tiers:
        cands = [q for q in qs.exclude(id__in=list(exclude))[:300] if q.content_hash not in idx.hashes or
                 not q.content_hash]
        if cands:
            return sorted(cands, key=lambda q: _bank_rank(q, salt))[0]
    return None


def _set_progress(assessment, job, done: int, total: int) -> None:
    from apps.assessments.models import Assessment

    pct = 100 if total <= 0 else min(99, int(done * 100 / total))
    assessment.generation_progress = pct
    Assessment.objects.filter(pk=assessment.pk).update(generation_progress=pct)
    if job is not None:
        job.progress = pct
        type(job).objects.filter(pk=job.pk).update(progress=pct)


def _renumber(assessment, slot_order: dict) -> None:
    items = list(assessment.items.select_related("question"))
    items.sort(key=lambda it: (0 if it.section == "mcq" else 1,
                               slot_order.get(skill_key(it.question.skill_name), 99),
                               DIFFICULTY_ORDER.get(it.question.difficulty, 1), it.created_at))
    for seq, it in enumerate(items, start=1):
        if it.sequence != seq:
            it.sequence = seq
            it.save(update_fields=["sequence", "updated_at"])


def generate_paper(assessment, job=None, *, bank_only: bool = False) -> None:
    """Build the paper: bank mix + AI drafts with validation and near-duplicate checks (AIG-03/04/07).

    Existing items are kept (a retry only fills what is missing). On AI failure after retries the assessment goes
    back to draft with generation_error set and the partial items kept, and AiError is raised. bank_only=True builds
    the remainder from approved bank questions only (AIG-10).
    """
    from apps.assessments.models import AssessmentQuestion, AssessmentStatus, QuestionSource

    a = assessment
    if a.is_frozen:
        raise ValueError(_("An approved assessment cannot be regenerated."))
    a.status = AssessmentStatus.GENERATING
    a.generation_error = ""
    a.generation_progress = 0
    a.save(update_fields=["status", "generation_error", "generation_progress", "updated_at"])

    try:
        slots = plan_slots(a)
    except ValueError as exc:
        a.status = AssessmentStatus.DRAFT
        a.generation_error = str(exc)
        a.save(update_fields=["status", "generation_error", "updated_at"])
        raise AiError(str(exc)) from exc
    skill_order: dict[str, int] = {}
    for s in slots:
        skill_order.setdefault(skill_key(s.skill), len(skill_order))

    # keep what is already in the paper (retry / bank-only after a failure)
    existing = list(a.items.select_related("question"))
    open_slots = list(slots)
    for it in existing:
        q = it.question
        match = next((s for s in open_slots if s.section == it.section and skill_key(s.skill) == skill_key(q.skill_name)
                      and s.difficulty == q.difficulty), None) or \
            next((s for s in open_slots if s.section == it.section and skill_key(s.skill) == skill_key(q.skill_name)),
                 None)
        if match:
            open_slots.remove(match)

    idx = _paper_index(a)
    used = {it.question_id for it in existing} | recently_served_question_ids(a)
    total, done = len(open_slots), 0
    salt = str(a.pk)
    shortfall = 0
    error: AiError | None = None

    def add_item(question, slot, source):
        nonlocal done
        AssessmentQuestion.objects.create(
            assessment=a, question=question, section=slot.section, sequence=slot.order + 1,
            points=(question.default_points or (CODING_POINTS if slot.section == "coding" else MCQ_POINTS))
            if source == QuestionSource.BANK else (CODING_POINTS if slot.section == "coding" else MCQ_POINTS),
            source=source, validation_issues=[])
        used.add(question.pk)
        done += 1
        _set_progress(a, job, done, total)

    # 1) bank share
    ai_slots: list[_Slot] = []
    for slot in open_slots:
        if slot.bank or bank_only:
            q = _pick_bank(slot, used, idx, salt, relax=bank_only)
            if q is not None:
                correct = _correct_texts(q) if slot.section == "mcq" else []
                idx.add(q.content_hash or content_hash(q.title or q.text, correct),
                        list(q.embedding) if q.embedding else None, q.title or q.text)
                add_item(q, slot, QuestionSource.BANK)
                continue
        if bank_only:
            shortfall += 1
        else:
            ai_slots.append(slot)

    # 2) AI drafts, grouped by (skill, type, difficulty)
    try:
        groups: dict[tuple, list[_Slot]] = {}
        for slot in ai_slots:
            groups.setdefault((slot.skill, slot.section, slot.qtype, slot.difficulty), []).append(slot)
        for (skill, section, qtype, difficulty), group in groups.items():
            if section == "coding":
                for slot in group:
                    q = generate_coding_question(a, skill, difficulty)
                    add_item(q, slot, QuestionSource.AI)
                continue
            idx.load_bank(skill, exclude_ids=used)
            for start in range(0, len(group), 5):
                chunk = group[start:start + 5]
                drafts = _draft_mcqs(a, skill, qtype, difficulty, len(chunk), idx)
                with transaction.atomic():
                    for slot, d in zip(chunk, drafts, strict=False):
                        q = _create_mcq(a, skill, slot.catalog_id, difficulty, d, d["hash"], d["vector"])
                        add_item(q, slot, QuestionSource.AI)
                shortfall += len(chunk) - len(drafts)
    except (AiError, Judge0Error) as exc:
        error = exc if isinstance(exc, AiError) else AiError(str(exc))

    _renumber(a, skill_order)
    count = a.items.count()
    if error is not None or (shortfall and not bank_only):
        a.status = AssessmentStatus.DRAFT
        msg = str(error) if error else _("%(n)d question(s) failed validation after %(r)d regenerations.") % {
            "n": shortfall, "r": MAX_REGENERATIONS}
        a.generation_error = (msg + " " + _("You can retry, or build the rest of the paper from the bank.")).strip()
        a.save(update_fields=["status", "generation_error", "updated_at"])
        raise error or AiError(a.generation_error)
    if bank_only and shortfall:
        a.generation_error = _("Only %(have)d of %(want)d questions could be filled from the bank.") % {
            "have": count, "want": len(slots)}
        a.status = AssessmentStatus.REVIEW if count >= 5 else AssessmentStatus.DRAFT
    else:
        a.status = AssessmentStatus.REVIEW
        a.generation_error = ""
    a.generation_progress = 100
    a.save(update_fields=["status", "generation_error", "generation_progress", "updated_at"])
    if job is not None:
        job.progress = 100
        type(job).objects.filter(pk=job.pk).update(progress=100)


# ============================================================================================ AIG-05
def _discard_draft(question) -> None:
    from apps.assessments.models import AssessmentQuestion, QuestionSource, QuestionStatus

    if question is None or question.status != QuestionStatus.DRAFT or question.source != QuestionSource.AI:
        return
    if AssessmentQuestion.objects.filter(question=question).exists():
        return
    try:
        question.delete()
    except ProtectedError:
        pass


def regenerate_item(item):
    """Replace one paper item with a freshly generated question of the same skill, type and difficulty."""
    from apps.assessments.models import QuestionSource

    a = item.assessment
    if a.is_frozen:
        raise ValueError(_("An approved assessment cannot be changed."))
    old = item.question
    skill, cid = canonical_skill(old.skill_name)
    if old.type == "coding":
        new = generate_coding_question(a, skill, old.difficulty, avoid=[old.title])
    else:
        idx = _paper_index(a)  # includes the old question, so the replacement differs from it
        idx.load_bank(skill)
        drafts = _draft_mcqs(a, skill, old.type, old.difficulty, 1, idx, feature="mcq_regenerate",
                             original=old.text)
        if not drafts:
            raise AiError(_("The AI could not produce a valid replacement question. Try again."))
        d = drafts[0]
        new = _create_mcq(a, skill, cid, old.difficulty, d, d["hash"], d["vector"])
    with transaction.atomic():
        item.question = new
        item.source = QuestionSource.AI
        item.validation_issues = []
        item.snapshot = {}
        item.save(update_fields=["question", "source", "validation_issues", "snapshot", "updated_at"])
        _discard_draft(old)
    return item


# ============================================================================================ COD-04 / COD-05
def _coding_issues(data: dict) -> list[str]:
    issues = []
    cases = [c for c in (data.get("test_cases") or []) if isinstance(c, dict)]
    if sum(1 for c in cases if c.get("visibility") == "visible") < 2:
        issues.append("visible_cases")
    if sum(1 for c in cases if c.get("visibility") == "hidden") < 5:
        issues.append("hidden_cases")
    if not str(data.get("reference_solution") or "").strip():
        issues.append("reference_solution")
    if data.get("reference_language") not in CODING_LANGUAGES:
        issues.append("reference_language")
    if not str(data.get("statement") or "").strip() or not str(data.get("title") or "").strip():
        issues.append("statement")
    if len(str(data.get("reference_solution") or "").encode()) > 64 * 1024:
        issues.append("reference_too_large")
    return issues


def _create_coding(assessment, skill: str, cid, difficulty: str, data: dict):
    from apps.assessments.models import (
        CodingProblem,
        ProblemStarterCode,
        ProblemTestCase,
        Question,
        QuestionSource,
        QuestionStatus,
    )
    from apps.core.security import encrypt

    title = str(data.get("title") or "").strip()[:300]
    statement = str(data.get("statement") or "").strip()
    t_ms, mem = clamp_limits(data.get("time_limit_ms") or 2000, data.get("memory_mb") or 256)
    starters = data.get("starter_codes") if isinstance(data.get("starter_codes"), dict) else {}
    with transaction.atomic():
        q = Question.objects.create(
            type="coding", title=title, text=statement, skill_name=skill, catalog_skill_id=cid,
            difficulty=difficulty, explanation=str(data.get("explanation") or "")[:4000],
            default_points=CODING_POINTS, source=QuestionSource.AI, status=QuestionStatus.DRAFT,
            language=assessment.language or "en", content_hash=content_hash(f"{title} {statement}"),
            created_by=assessment.created_by,
        )
        examples = [{"input": str(e.get("input", "")), "output": str(e.get("output", "")),
                     "explanation": str(e.get("explanation", ""))}
                    for e in (data.get("examples") or []) if isinstance(e, dict)][:5]
        CodingProblem.objects.create(
            question=q, input_format=str(data.get("input_format") or ""), output_format=str(data.get("output_format") or ""),
            constraints=str(data.get("constraints") or ""), examples=examples, time_limit_ms=t_ms, memory_mb=mem,
            allowed_languages=list(CODING_LANGUAGES), reference_language=data.get("reference_language") or "python",
            reference_solution_enc=encrypt(str(data.get("reference_solution") or "")),
        )
        ProblemStarterCode.objects.bulk_create([
            ProblemStarterCode(question=q, language=lang,
                               code=str(starters.get(lang) or fake.STARTER_CODES[lang])[:20000])
            for lang in CODING_LANGUAGES
        ])
        seq = {"visible": 0, "hidden": 0}
        rows = []
        for c in data.get("test_cases") or []:
            if not isinstance(c, dict):
                continue
            vis = "visible" if c.get("visibility") == "visible" else "hidden"
            seq[vis] += 1
            rows.append(ProblemTestCase(
                question=q, visibility=vis, input=str(c.get("input") or ""),
                expected_output=str(c.get("expected_output") or ""),
                weight=_dec(c.get("weight", 1) or 1, "0.01", 0.01, 999) or Decimal("1"), sequence=seq[vis],
                explanation=str(c.get("explanation") or "")[:2000]))
        ProblemTestCase.objects.bulk_create(rows)
    return q


def generate_coding_question(assessment, skill: str, difficulty: str, *, avoid: list[str] | None = None):
    """Generate a coding problem with reference solution and tests, then verify it in Judge0 (COD-04/05).

    A problem whose reference fails is regenerated up to 3 times; the last one is then kept as "needs_fix".
    """
    from apps.assessments.models import Question, QuestionStatus, VerificationStatus

    name, cid = canonical_skill(skill)
    titles = list(avoid or [])
    titles += list(assessment.items.filter(question__type="coding").values_list("question__title", flat=True))
    titles += list(Question.objects.filter(type="coding", skill_name__iexact=name, status=QuestionStatus.APPROVED)
                   .values_list("title", flat=True)[:30])
    last = None
    last_error = ""
    for attempt in range(1, MAX_REGENERATIONS + 1):
        data = complete_json("coding_generate", {
            "skill": name, "difficulty": difficulty, "context": _context_text(assessment),
            "instruction": assessment.ai_instruction or "-", "avoid": titles[-30:],
            "seed": f"{assessment.pk}:{name}:{difficulty}:{attempt}:{len(titles)}",
        }, tier="gen", language=assessment.language or "en", related=assessment, user=assessment.created_by)
        issues = _coding_issues(data)
        if issues:
            last_error = ", ".join(issues)
            continue
        q = _create_coding(assessment, name, cid, difficulty, data)
        if last is not None:
            _discard_draft(last)
        last = q
        if verify_coding(q):
            return q
        titles.append(q.title)
    if last is None:
        raise AiError(_("The AI could not produce a valid coding problem (%(issues)s).") % {"issues": last_error})
    cp = last.coding
    cp.verification_status = VerificationStatus.NEEDS_FIX
    cp.save(update_fields=["verification_status", "updated_at"])
    return last


def verify_coding(question) -> bool:
    """Run the reference solution on every case in Judge0 (COD-05); store the outcome on the CodingProblem."""
    from apps.assessments.models import VerificationStatus
    from apps.core.security import decrypt

    cp = question.coding
    cases = list(question.test_cases.all().order_by("visibility", "sequence"))
    detail: dict = {"cases": [], "passed": 0, "total": len(cases)}
    passed = False
    try:
        source = decrypt(cp.reference_solution_enc)
    except Exception:
        source = ""
    if not source.strip():
        detail["error"] = _("There is no reference solution.")
    elif sum(1 for c in cases if c.visibility == "visible") < 2 or sum(1 for c in cases if c.visibility == "hidden") < 5:
        detail["error"] = _("At least 2 visible and 5 hidden test cases are required.")
    else:
        try:
            results = run_cases(cp.reference_language, source, cases, cp.time_limit_ms, cp.memory_mb)
            by_id = {c.pk: c for c in cases}
            for r in results:
                c = by_id.get(r.case_id)
                within = r.time_ms is None or r.time_ms <= cp.time_limit_ms
                ok = r.passed and within
                detail["cases"].append({"case_id": str(r.case_id), "visibility": c.visibility if c else "",
                                        "sequence": c.sequence if c else 0, "status": r.status, "passed": ok,
                                        "time_ms": r.time_ms, "memory_kb": r.memory_kb,
                                        "stdout": (r.stdout or "")[:500], "compile_output": (r.compile_output or "")[:500]})
                detail["passed"] += 1 if ok else 0
            passed = bool(results) and detail["passed"] == len(cases)
        except Judge0Error as exc:
            detail["error"] = str(exc)
    cp.verification_status = VerificationStatus.PASSED if passed else VerificationStatus.FAILED
    cp.verification_attempts = (cp.verification_attempts or 0) + 1
    cp.verified_at = timezone.now()
    cp.verification_detail = detail
    cp.save(update_fields=["verification_status", "verification_attempts", "verified_at", "verification_detail",
                           "updated_at"])
    return passed
