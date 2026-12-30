"""Hiring business logic: JDs, org candidates, applications, resumes, bulk upload (PRD JD-*, CAN-*).

Views stay thin and call these functions. AI work (extraction, parsing, match score) is delegated to
`apps.ai` through the interfaces in docs/CONTRACTS.md section 4; those imports are done lazily so this
module can be imported before the AI module is loaded.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import uuid
import zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.text import get_valid_filename
from django.utils.translation import gettext as _

from apps.core.storage import TenantStorage

from .models import (
    Application,
    ApplicationStatus,
    CandidateSkill,
    Importance,
    JdSkill,
    JdStatus,
    JobDescription,
    OrgCandidate,
    ParseStatus,
    SkillSource,
)

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 5 * 1024 * 1024  # PRD 8.7
MAX_BULK_FILES = 50  # PRD 8.7 / CAN-06
MAX_ZIP_BYTES = 60 * 1024 * 1024
RESUME_EXTS = {".pdf", ".docx"}
JD_EXTS = {".pdf", ".docx", ".txt"}
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

ST = ApplicationStatus
# PRD 8.6: Added -> Scanned -> Assessment sent -> In progress -> Submitted -> Shortlisted or Rejected.
# A decision (shortlist/reject) can be taken at any stage and can be reversed between the two outcomes.
TRANSITIONS: dict[str, set[str]] = {
    ST.ADDED: {ST.SCANNED, ST.ASSESSMENT_SENT, ST.SHORTLISTED, ST.REJECTED},
    ST.SCANNED: {ST.ASSESSMENT_SENT, ST.SHORTLISTED, ST.REJECTED},
    ST.ASSESSMENT_SENT: {ST.IN_PROGRESS, ST.SUBMITTED, ST.SHORTLISTED, ST.REJECTED},
    ST.IN_PROGRESS: {ST.SUBMITTED, ST.SHORTLISTED, ST.REJECTED},
    ST.SUBMITTED: {ST.SHORTLISTED, ST.REJECTED},
    ST.SHORTLISTED: {ST.REJECTED},
    ST.REJECTED: {ST.SHORTLISTED},
}
HR_DECISIONS = (ST.SHORTLISTED, ST.REJECTED)

MATCH_PARTS = [("core", 50), ("nice", 15), ("experience", 15), ("depth", 10), ("semantic", 10)]


class HiringError(Exception):
    """Business rule violation; message is user-facing (translated)."""


def _audit(request, action, entity, detail=None):
    from apps.audit.services import audit

    audit(request, action, entity, detail or {})


# ============================================================ file validation
def validate_upload(name: str, size: int, allowed: set[str]) -> str:
    """Server-side type/size check (PRD 8.7). Returns the lower-case extension."""
    ext = PurePosixPath(name or "").suffix.lower()
    if ext not in allowed:
        kinds = ", ".join(sorted(e.lstrip(".").upper() for e in allowed))
        raise ValidationError(_("Unsupported file type. Allowed: %(kinds)s.") % {"kinds": kinds})
    if size > MAX_FILE_BYTES:
        raise ValidationError(_("The file is larger than 5 MB."))
    if size == 0:
        raise ValidationError(_("The file is empty."))
    return ext


def extract(name: str, data: bytes) -> str:
    """Text from a PDF/DOCX/TXT file; image-only files are rejected (ExtractError -> ValidationError)."""
    from apps.ai.textextract import ExtractError, extract_text

    try:
        text = extract_text(name, data)
    except ExtractError as exc:
        raise ValidationError(str(exc)) from exc
    if not (text or "").strip():
        raise ValidationError(_("No text could be read from this file. Scanned images are not supported."))
    return text


def safe_filename(name: str) -> str:
    base = PurePosixPath((name or "").replace("\\", "/")).name
    try:
        clean = get_valid_filename(base)
    except Exception:  # noqa: BLE001 - get_valid_filename raises SuspiciousFileOperation on empty names
        clean = ""
    return (clean or "file")[-150:]


def to_decimal(value, default=None):
    if value in (None, ""):
        return default
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError(_("Enter a number.")) from None
    if d < 0 or d > 99:
        raise ValidationError(_("Enter a number between 0 and 99."))
    return d.quantize(Decimal("0.1"))


# ============================================================ JDs
def active_job(target, kinds: tuple[str, ...]):
    from apps.ai.models import AiJob, JobStatus

    return (AiJob.objects.filter(target_id=target.pk, kind__in=kinds,
                                 status__in=[JobStatus.QUEUED, JobStatus.RUNNING]).order_by("-created_at").first())


def start_jd_extraction(jd: JobDescription, user=None):
    from apps.ai.jobs import start_job

    jd.extraction_status = "pending"
    jd.save(update_fields=["extraction_status", "updated_at"])
    return start_job("jd_extract", jd, {"redirect": reverse("hiring:jd_detail", args=[jd.pk])}, user=user)


def save_jd(jd: JobDescription, *, user, request=None, text_changed: bool,
            upload=None) -> tuple[JobDescription, object]:
    """Persist a JD (create or edit). Stores the uploaded source file and starts AI extraction when the text changed."""
    creating = jd._state.adding
    if creating:
        jd.owner = user
    with transaction.atomic():
        jd.save()
        if upload is not None:
            name, data = upload
            path = f"jds/{jd.pk}/{safe_filename(name)}"
            TenantStorage().save(path, data)
            jd.source_file_path = path
            jd.save(update_fields=["source_file_path", "updated_at"])
        _audit(request, "jd.create" if creating else "jd.update", jd, {"title": jd.title})
        job = start_jd_extraction(jd, user) if (creating or text_changed) else None
    return jd, job


def validate_open(jd: JobDescription) -> list[str]:
    """JD-03: a JD opens only with >= 1 skill and min experience not above max."""
    errors = []
    if not jd.skills.exists():
        errors.append(_("Add at least one skill before opening this JD."))
    if jd.experience_min is not None and jd.experience_max is not None and jd.experience_min > jd.experience_max:
        errors.append(_("Minimum experience cannot be above maximum experience."))
    return errors


def set_jd_status(jd: JobDescription, new: str, *, request=None) -> JobDescription:
    allowed = {JdStatus.DRAFT: {JdStatus.OPEN}, JdStatus.OPEN: {JdStatus.CLOSED}, JdStatus.CLOSED: set()}
    if new not in allowed.get(jd.status, set()):
        raise HiringError(_("This JD cannot move from %(old)s to %(new)s.") % {
            "old": jd.get_status_display(), "new": JdStatus(new).label})
    if new == JdStatus.OPEN:
        errors = validate_open(jd)
        if errors:
            raise HiringError(" ".join(errors))
        jd.opened_at = timezone.now()
    else:
        jd.closed_at = timezone.now()
    old = jd.status
    jd.status = new
    jd.save(update_fields=["status", "opened_at", "closed_at", "updated_at"])
    _audit(request, f"jd.{new}", jd, {"from": old, "to": new})
    return jd


def duplicate_jd(jd: JobDescription, *, user, request=None) -> JobDescription:
    """JD-04: copy fields and skills into a new draft owned by the user."""
    with transaction.atomic():
        copy = JobDescription.objects.create(
            title=(_("%(title)s (copy)") % {"title": jd.title})[:200], department=jd.department,
            location=jd.location, employment_type=jd.employment_type, experience_min=jd.experience_min,
            experience_max=jd.experience_max, description_text=jd.description_text, seniority=jd.seniority,
            status=JdStatus.DRAFT, extraction_status=jd.extraction_status if jd.extraction_status == "done" else "none",
            embedding=jd.embedding, owner=user,
        )
        JdSkill.objects.bulk_create([
            JdSkill(jd=copy, skill_name=s.skill_name, catalog_skill_id=s.catalog_skill_id, importance=s.importance,
                    weight=s.weight, expected_years=s.expected_years)
            for s in jd.skills.all()
        ])
        _audit(request, "jd.duplicate", copy, {"source": str(jd.pk)})
    return copy


def _canonical(name: str):
    from apps.ai.skills import canonical_skill

    name = (name or "").strip()[:100]
    if not name:
        raise HiringError(_("Enter a skill name."))
    canon, cat_id = canonical_skill(name)
    return (canon or name).strip(), cat_id


def add_jd_skill(jd: JobDescription, name: str, importance: str = Importance.CORE, *,
                 request=None) -> JdSkill:
    canon, cat_id = _canonical(name)
    if jd.skills.filter(skill_name__iexact=canon).exists():
        raise HiringError(_("%(skill)s is already on this JD.") % {"skill": canon})
    if importance not in Importance.values:
        importance = Importance.CORE
    skill = JdSkill.objects.create(jd=jd, skill_name=canon, catalog_skill_id=cat_id, importance=importance)
    _audit(request, "jd.skill_add", jd, {"skill": canon, "importance": importance})
    recompute_for_jd(jd)
    return skill


def update_jd_skill(skill: JdSkill, *, importance=None, weight=None, expected_years="__keep__",
                    request=None) -> JdSkill:
    if importance is not None:
        if importance not in Importance.values:
            raise HiringError(_("Unknown importance."))
        skill.importance = importance
    if weight not in (None, ""):
        try:
            w = Decimal(str(weight))
        except (InvalidOperation, ValueError):
            raise HiringError(_("Weight must be a number.")) from None
        if not Decimal("0.1") <= w <= Decimal("10"):
            raise HiringError(_("Weight must be between 0.1 and 10."))
        skill.weight = w.quantize(Decimal("0.01"))
    if expected_years != "__keep__":
        try:
            skill.expected_years = to_decimal(expected_years)
        except ValidationError as exc:
            raise HiringError(exc.messages[0]) from None
    skill.save()
    _audit(request, "jd.skill_update", skill.jd, {"skill": skill.skill_name, "importance": skill.importance,
                                                  "weight": str(skill.weight),
                                                  "expected_years": str(skill.expected_years or "")})
    recompute_for_jd(skill.jd)
    return skill


def remove_jd_skill(skill: JdSkill, *, request=None) -> None:
    jd = skill.jd
    name = skill.skill_name
    skill.delete()
    _audit(request, "jd.skill_remove", jd, {"skill": name})
    recompute_for_jd(jd)


def jd_counts(qs) -> dict[str, int]:
    from django.db.models import Count

    counts = {row["status"]: row["n"] for row in qs.values("status").annotate(n=Count("id"))}
    counts["all"] = sum(counts.values())
    return counts


# ============================================================ match score
def compute(app: Application) -> None:
    from apps.ai.services import compute_match

    try:
        compute_match(app)
    except Exception:  # noqa: BLE001 - a failed score must not break the HR action; shown as "not scored"
        log.exception("compute_match failed for application %s", app.pk)


def recompute_for_jd(jd: JobDescription) -> None:
    for app in jd.applications.select_related("org_candidate", "jd"):
        compute(app)


def recompute_for_candidate(oc: OrgCandidate) -> None:
    """CAN-04: editing skills or experience recomputes every application of the candidate instantly."""
    for app in oc.applications.select_related("jd", "org_candidate"):
        compute(app)


def match_parts(app: Application) -> list[dict]:
    """Five-part breakdown as display rows: key, label, points, max, pct."""
    from django.utils.translation import gettext_lazy as gl

    labels = {"core": gl("Core skills"), "nice": gl("Nice to have"), "experience": gl("Experience fit"),
              "depth": gl("Skill depth"), "semantic": gl("Semantic similarity")}
    parts = (app.match_breakdown or {}).get("parts") or {}
    rows = []
    for key, mx in MATCH_PARTS:
        try:
            v = float(parts.get(key) or 0)
        except (TypeError, ValueError):
            v = 0.0
        rows.append({"key": key, "label": labels[key], "points": round(v, 1), "max": mx,
                     "pct": max(0, min(100, round(v / mx * 100)))})
    return rows


# ============================================================ candidates
@dataclass
class AddResult:
    org_candidate: OrgCandidate
    application: Application | None
    reused: bool
    job: object | None


def find_existing(email: str) -> OrgCandidate | None:
    return OrgCandidate.objects.filter(email__iexact=(email or "").strip()).first()


def store_resume(oc: OrgCandidate, name: str, data: bytes, text: str | None = None) -> bool:
    """Save the resume to resumes/<oc_id>/<filename>. Returns True when the content is new (needs parsing)."""
    digest = hashlib.sha256(data).hexdigest()
    if oc.resume_path and oc.resume_sha256 == digest:
        return False
    if text is None:
        text = extract(name, data)
    storage = TenantStorage()
    fname = safe_filename(name)
    path = f"resumes/{oc.pk}/{fname}"
    old = oc.resume_path
    storage.save(path, data)
    if old and old != path:
        storage.delete(old)
    oc.resume_path, oc.resume_filename, oc.resume_sha256 = path, fname, digest
    oc.resume_text = text
    oc.parse_status = ParseStatus.PENDING
    oc.parse_error = ""
    oc.save(update_fields=["resume_path", "resume_filename", "resume_sha256", "resume_text", "parse_status",
                           "parse_error", "updated_at"])
    return True


def start_parse(oc: OrgCandidate, user=None):
    from apps.ai.jobs import start_job

    return start_job("resume_parse", oc, {"redirect": reverse("hiring:candidate_detail", args=[oc.pk])}, user=user)


def add_to_jd(oc: OrgCandidate, jd: JobDescription, *, user, request=None, score: bool = True) -> Application:
    """Create the Application for this JD (JD-03: closed JDs accept no candidates)."""
    if jd.status == JdStatus.CLOSED:
        raise HiringError(_("This JD is closed and accepts no new candidates."))
    if Application.objects.filter(jd=jd, org_candidate=oc).exists():
        raise HiringError(_("%(name)s is already in the pipeline for %(jd)s.") % {"name": oc.name, "jd": jd.title})
    status = ST.SCANNED if oc.parse_status == ParseStatus.PARSED else ST.ADDED
    try:
        with transaction.atomic():
            app = Application.objects.create(jd=jd, org_candidate=oc, owner=user, status=status,
                                             status_changed_at=timezone.now())
    except IntegrityError:
        raise HiringError(_("%(name)s is already in the pipeline for %(jd)s.") % {
            "name": oc.name, "jd": jd.title}) from None
    _audit(request, "application.create", app, {"jd": str(jd.pk), "candidate": str(oc.pk)})
    if score and oc.parse_status != ParseStatus.PENDING:
        compute(app)
    return app


def create_or_get_org_candidate(*, name: str, email: str, phone: str = "", user, experience=None,
                                request=None) -> tuple[OrgCandidate, bool]:
    """CAN-02: one OrgCandidate per email. Returns (record, created)."""
    email = (email or "").strip().lower()
    existing = find_existing(email)
    if existing:
        changed = []
        if phone and not existing.phone:
            existing.phone = phone
            changed.append("phone")
        if experience is not None and existing.total_experience_years is None:
            existing.total_experience_years = experience
            changed.append("total_experience_years")
        if changed:
            existing.save(update_fields=[*changed, "updated_at"])
        _audit(request, "candidate.reuse", existing, {})
        return existing, False
    oc = OrgCandidate.objects.create(name=name.strip()[:200], email=email, phone=(phone or "").strip()[:40],
                                     total_experience_years=experience, owner=user)
    _audit(request, "candidate.create", oc, {})
    return oc, True


def add_candidate(*, name, email, phone="", experience=None, resume=None, jd=None, user, request=None) -> AddResult:
    """S31 single add. `resume` is (filename, bytes, text) already validated, or None."""
    if jd is not None and jd.status == JdStatus.CLOSED:
        raise HiringError(_("This JD is closed and accepts no new candidates."))
    if jd is not None:
        existing = find_existing(email)
        if existing and Application.objects.filter(jd=jd, org_candidate=existing).exists():
            raise HiringError(_("%(name)s is already in the pipeline for %(jd)s.") % {
                "name": existing.name, "jd": jd.title})
    job = None
    with transaction.atomic():
        oc, created = create_or_get_org_candidate(name=name, email=email, phone=phone, user=user,
                                                  experience=experience, request=request)
        needs_parse = False
        if resume is not None:
            needs_parse = store_resume(oc, resume[0], resume[1], resume[2])
        app = add_to_jd(oc, jd, user=user, request=request, score=not needs_parse) if jd is not None else None
        if needs_parse:
            job = start_parse(oc, user)
    return AddResult(oc, app, not created, job)


def after_resume_parsed(oc: OrgCandidate) -> None:
    """Idempotent follow-up once parsing finished: applications Added -> Scanned and match scores computed."""
    oc.refresh_from_db()
    if oc.parse_status != ParseStatus.PARSED:
        return
    now = timezone.now()
    for app in oc.applications.select_related("jd", "org_candidate"):
        if app.status == ST.ADDED:
            app.status, app.status_changed_at = ST.SCANNED, now
            app.save(update_fields=["status", "status_changed_at", "updated_at"])
        compute(app)


def sync_parsed(oc: OrgCandidate) -> None:
    """Called on page views: finishes the Added -> Scanned step if the parse job completed meanwhile."""
    if oc.parse_status == ParseStatus.PARSED and oc.applications.filter(status=ST.ADDED).exists():
        after_resume_parsed(oc)


def change_status(app: Application, new: str, *, note: str = "", request=None, system: bool = False) -> Application:
    """CAN-07 / PRD 8.6: validated status change with optional note, audited."""
    if new not in ST.values:
        raise HiringError(_("Unknown status."))
    if new == app.status:
        raise HiringError(_("The application is already %(status)s.") % {"status": app.get_status_display()})
    if new not in TRANSITIONS.get(app.status, set()):
        raise HiringError(_("Cannot move from %(old)s to %(new)s.") % {
            "old": app.get_status_display(), "new": ST(new).label})
    if not system and new not in HR_DECISIONS:
        raise HiringError(_("This status is set automatically by the assessment flow."))
    old = app.status
    app.status = new
    app.status_note = (note or "").strip()[:500]
    app.status_changed_at = timezone.now()
    app.save(update_fields=["status", "status_note", "status_changed_at", "updated_at"])
    _audit(request, "application.status", app, {"from": old, "to": new, "note": app.status_note})
    return app


def bulk_change_status(apps, new: str, *, note: str = "", request=None) -> tuple[int, list[str]]:
    done, errors = 0, []
    for app in apps:
        try:
            change_status(app, new, note=note, request=request)
            done += 1
        except HiringError as exc:
            errors.append(f"{app.org_candidate.name}: {exc}")
    return done, errors


def set_candidate_skill(oc: OrgCandidate, name: str, years=None, *, request=None) -> CandidateSkill:
    canon, cat_id = _canonical(name)
    try:
        yrs = to_decimal(years)
    except ValidationError as exc:
        raise HiringError(exc.messages[0]) from None
    skill = oc.skills.filter(skill_name__iexact=canon).first()
    if skill:
        skill.years, skill.source = yrs, SkillSource.HR
        skill.save(update_fields=["years", "source", "updated_at"])
    else:
        skill = CandidateSkill.objects.create(org_candidate=oc, skill_name=canon, catalog_skill_id=cat_id,
                                              years=yrs, source=SkillSource.HR)
    _audit(request, "candidate.skill_set", oc, {"skill": canon, "years": str(yrs or "")})
    recompute_for_candidate(oc)
    return skill


def update_candidate_skill_years(skill: CandidateSkill, years, *, request=None) -> CandidateSkill:
    try:
        skill.years = to_decimal(years)
    except ValidationError as exc:
        raise HiringError(exc.messages[0]) from None
    skill.source = SkillSource.HR
    skill.save(update_fields=["years", "source", "updated_at"])
    _audit(request, "candidate.skill_set", skill.org_candidate, {"skill": skill.skill_name,
                                                                 "years": str(skill.years or "")})
    recompute_for_candidate(skill.org_candidate)
    return skill


def remove_candidate_skill(skill: CandidateSkill, *, request=None) -> None:
    oc = skill.org_candidate
    name = skill.skill_name
    skill.delete()
    _audit(request, "candidate.skill_remove", oc, {"skill": name})
    recompute_for_candidate(oc)


def update_candidate(oc: OrgCandidate, data: dict, *, request=None) -> OrgCandidate:
    fields = []
    for key in ("name", "phone", "location", "current_title", "total_experience_years", "notes"):
        if key in data and getattr(oc, key) != data[key]:
            setattr(oc, key, data[key])
            fields.append(key)
    if fields:
        oc.save(update_fields=[*fields, "updated_at"])
        _audit(request, "candidate.update", oc, {"fields": fields})
        if "total_experience_years" in fields:
            recompute_for_candidate(oc)
    return oc


def parsed_display(oc: OrgCandidate) -> dict:
    """Normalise the AI `parsed` JSON (shape may vary) into lists of display strings."""
    parsed = oc.parsed or {}

    def item(v):
        if isinstance(v, dict):
            title = v.get("title") or v.get("role") or v.get("degree") or v.get("name") or ""
            org = v.get("company") or v.get("institution") or v.get("issuer") or v.get("school") or ""
            start = v.get("from") or v.get("start") or ""
            end = v.get("to") or v.get("end") or v.get("year") or ""
            main = " · ".join(str(x) for x in (title, org) if x)
            span = " – ".join(str(x) for x in (start, end) if x)
            return {"main": main or ", ".join(str(x) for x in v.values() if x), "span": span}
        return {"main": str(v), "span": ""}

    def lst(key, *alts):
        for k in (key, *alts):
            v = parsed.get(k)
            if v:
                return [item(x) for x in (v if isinstance(v, list) else [v])][:20]
        return []

    return {"summary": str(parsed.get("summary") or ""), "roles": lst("roles", "experience", "work"),
            "education": lst("education"), "certifications": lst("certifications", "certs")}


# ============================================================ bulk upload (CAN-06)
def stage_bulk_files(files: list[tuple[str, bytes]]) -> list[dict]:
    """Validate an upload of up to 50 resumes or one zip, store each under bulk/<batch>/ and return job params.

    Raises ValidationError for request-level problems (too many files, bad zip). Per-file problems
    (type/size) are returned as entries with an `error` so they show in the job's error list.
    """
    if not files:
        raise ValidationError(_("Choose at least one file."))
    expanded: list[tuple[str, bytes | None, str]] = []  # name, data, error
    zips = [f for f in files if f[0].lower().endswith(".zip")]
    if zips:
        if len(files) != 1:
            raise ValidationError(_("Upload either up to 50 resumes or a single zip file, not both."))
        name, data = zips[0]
        if len(data) > MAX_ZIP_BYTES:
            raise ValidationError(_("The zip file is too large."))
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise ValidationError(_("The zip file could not be opened.")) from None
        entries = [i for i in zf.infolist() if not i.is_dir() and not PurePosixPath(i.filename).name.startswith(".")
                   and "__MACOSX" not in i.filename]
        if len(entries) > MAX_BULK_FILES:
            raise ValidationError(_("A zip can hold at most %(n)d resumes.") % {"n": MAX_BULK_FILES})
        for info in entries:
            ename = PurePosixPath(info.filename.replace("\\", "/")).name
            try:
                validate_upload(ename, info.file_size, RESUME_EXTS)
                with zf.open(info) as fh:
                    content = fh.read(MAX_FILE_BYTES + 1)
                if len(content) > MAX_FILE_BYTES:
                    raise ValidationError(_("The file is larger than 5 MB."))
                expanded.append((ename, content, ""))
            except ValidationError as exc:
                expanded.append((ename, None, exc.messages[0]))
    else:
        if len(files) > MAX_BULK_FILES:
            raise ValidationError(_("You can upload at most %(n)d files at a time.") % {"n": MAX_BULK_FILES})
        for name, data in files:
            try:
                validate_upload(name, len(data), RESUME_EXTS)
                expanded.append((name, data, ""))
            except ValidationError as exc:
                expanded.append((name, None, exc.messages[0]))
    if not expanded:
        raise ValidationError(_("The zip file contains no resumes."))
    batch = uuid.uuid4().hex
    storage = TenantStorage()
    out = []
    for i, (name, data, error) in enumerate(expanded):
        entry = {"name": safe_filename(name), "path": "", "error": error}
        if data is not None:
            entry["path"] = storage.save(f"bulk/{batch}/{i:02d}_{safe_filename(name)}", data)
        out.append(entry)
    return out


def start_bulk_upload(jd: JobDescription, files: list[tuple[str, bytes]], *, user, request=None):
    from apps.ai.jobs import start_job

    if jd.status == JdStatus.CLOSED:
        raise HiringError(_("This JD is closed and accepts no new candidates."))
    entries = stage_bulk_files(files)
    job = start_job("bulk_upload", jd, {"jd_id": str(jd.pk), "user_id": str(user.pk), "files": entries}, user=user)
    _audit(request, "candidate.bulk_upload", jd, {"files": len(entries), "job": str(job.pk)})
    return job


def _guess_name(text: str, filename: str) -> str:
    for line in (text or "").splitlines()[:8]:
        line = line.strip()
        if 2 <= len(line) <= 60 and not EMAIL_RE.search(line) and not any(ch.isdigit() for ch in line) \
                and len(line.split()) <= 5:
            return line
    stem = PurePosixPath(filename).stem
    stem = re.sub(r"(?i)[_\-.]+|resume|cv", " ", stem)
    return " ".join(stem.split()).title() or filename


def _process_one(entry: dict, jd: JobDescription, user) -> dict:
    name = entry.get("name", "")
    if entry.get("error"):
        return {"name": name, "status": "error", "message": entry["error"]}
    storage = TenantStorage()
    try:
        data = storage.read(entry["path"])
        text = extract(name, data)
    except ValidationError as exc:
        return {"name": name, "status": "error", "message": exc.messages[0]}
    except FileNotFoundError:
        return {"name": name, "status": "error", "message": _("The uploaded file is missing.")}
    m = EMAIL_RE.search(text)
    if not m:
        return {"name": name, "status": "error", "message": _("No email address found in the resume.")}
    email = m.group(0).strip(".").lower()
    phone_m = PHONE_RE.search(text)
    existing = find_existing(email)
    if existing and Application.objects.filter(jd=jd, org_candidate=existing).exists():
        return {"name": name, "status": "skipped", "candidate_id": str(existing.pk),
                "message": _("%(email)s is already in this JD's pipeline.") % {"email": email}}
    with transaction.atomic():
        oc, created = create_or_get_org_candidate(name=_guess_name(text, name), email=email,
                                                  phone=phone_m.group(0).strip() if phone_m else "", user=user)
        needs_parse = False
        if created or not oc.resume_path:
            needs_parse = store_resume(oc, name, data, text)
        app = add_to_jd(oc, jd, user=user, score=not needs_parse)
    if needs_parse:
        from apps.ai.services import parse_resume

        try:
            parse_resume(oc)
            oc.refresh_from_db()
            if oc.parse_status == ParseStatus.PENDING:
                oc.parse_status = ParseStatus.PARSED
                oc.save(update_fields=["parse_status", "updated_at"])
            parsed_name = (oc.parsed or {}).get("name")
            if created and parsed_name and isinstance(parsed_name, str):
                oc.name = parsed_name.strip()[:200]
                oc.save(update_fields=["name", "updated_at"])
        except Exception as exc:  # noqa: BLE001 - record per-file failure, keep going
            log.warning("bulk resume parse failed for %s: %s", name, exc)
            oc.parse_status, oc.parse_error = ParseStatus.FAILED, str(exc)[:500]
            oc.save(update_fields=["parse_status", "parse_error", "updated_at"])
        after_resume_parsed(oc)
        if oc.parse_status != ParseStatus.PARSED:
            compute(app)
    return {"name": name, "status": "added" if created else "reused", "candidate_id": str(oc.pk),
            "candidate": oc.name, "message": "" if created else _("Existing candidate reused.")}


def process_bulk_upload(job) -> None:
    """Called by the AI task router for kind `bulk_upload`. Updates job.progress and job.result per file."""
    from apps.accounts.models import User

    params = job.params or {}
    jd = JobDescription.objects.get(pk=params["jd_id"])
    user = User.objects.filter(pk=params.get("user_id")).first() or job.created_by or jd.owner
    entries = params.get("files") or []
    results: list[dict] = []
    total = max(1, len(entries))
    storage = TenantStorage()
    redirect = reverse("hiring:bulk_status", args=[jd.pk, job.pk])
    for i, entry in enumerate(entries, start=1):
        if jd.status == JdStatus.CLOSED:
            res = {"name": entry.get("name", ""), "status": "error",
                   "message": _("This JD is closed and accepts no new candidates.")}
        else:
            try:
                res = _process_one(entry, jd, user)
            except HiringError as exc:
                res = {"name": entry.get("name", ""), "status": "error", "message": str(exc)}
            except Exception as exc:  # noqa: BLE001 - one bad file must not stop the batch
                log.exception("bulk upload file failed")
                res = {"name": entry.get("name", ""), "status": "error",
                       "message": _("Unexpected error: %(e)s") % {"e": str(exc)[:200]}}
        if entry.get("path"):
            storage.delete(entry["path"])
        results.append(res)
        job.progress = round(i / total * 100)
        job.result = {**(job.result or {}), "files": results, "redirect": redirect,
                      "added": sum(1 for r in results if r["status"] in ("added", "reused")),
                      "errors": sum(1 for r in results if r["status"] == "error")}
        job.save(update_fields=["progress", "result", "updated_at"])
        jd.refresh_from_db(fields=["status"])
