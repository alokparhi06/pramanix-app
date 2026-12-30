"""Candidate test runner: start, resume, navigate, answer, events, coding Run/Submit, submit.

The server owns every rule that matters (TST-03..06, ACH-02, ACH-04, PRC-08..10): the overall deadline,
per-question deadlines, no going back, the focus limit and the single active session. The browser only
displays state and reports events. All functions run inside the client's schema.
"""
from __future__ import annotations

import logging
import random
import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.assessments.models import AssessmentQuestion, Difficulty, InvitationStatus, QuestionType
from apps.testing.models import (
    Answer,
    Attempt,
    AttemptQuestion,
    AttemptSession,
    CaseStatus,
    CodingSubmission,
    ProctoringEvent,
    ProctoringStatus,
    SubmissionStatus,
    SubmissionTestResult,
)

from . import proctoring as P

log = logging.getLogger(__name__)

GRACE = timedelta(seconds=3)  # network latency allowance on deadlines
FAST_ANSWER_SECONDS = 3
SESSION_STALE = timedelta(minutes=10)
MAX_RUNS = 10
MAX_SUBMITS = 5
SOURCE_MAX_BYTES = 64 * 1024
RUN_RESULT_TTL = 600
CHOICE_TYPES = (QuestionType.MCQ_SINGLE, QuestionType.MCQ_MULTI, QuestionType.TRUE_FALSE)
LANG_LABELS = {"python": "Python", "javascript": "JavaScript", "java": "Java", "csharp": "C#"}
MONACO_IDS = {"python": "python", "javascript": "javascript", "java": "java", "csharp": "csharp"}


class RunnerError(Exception):
    """A rule refused the request. `code` is stable for the browser; `message` is user-facing."""

    def __init__(self, code: str, status: int = 409, message: str = ""):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message or code


# --------------------------------------------------------------------------- helpers
def _finalize(attempt, reason: str):
    from apps.testing.services.scoring import finalize_attempt

    return finalize_attempt(attempt, reason)


def _sync_index(invitation) -> None:
    try:
        from apps.assessments.invitations import sync_index

        sync_index(invitation)
    except Exception:  # noqa: BLE001 - the public index is a convenience; never block the test
        log.exception("sync_index failed invitation=%s", invitation.pk)


def _content(item) -> dict:
    from apps.testing.services.scoring import question_content

    return question_content(item)


def _schema() -> str:
    return getattr(connection, "schema_name", "public")


def _q2(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def render_text(text: str, inline: bool = False) -> str:
    """Question markdown -> sanitised HTML (code blocks, lists, tables, emphasis)."""
    import bleach
    import markdown

    html = markdown.markdown(text or "", extensions=["fenced_code", "tables", "sane_lists", "nl2br"])
    tags = {"p", "br", "strong", "em", "b", "i", "u", "code", "pre", "ul", "ol", "li", "blockquote", "table",
            "thead", "tbody", "tr", "th", "td", "h3", "h4", "hr", "sub", "sup", "span"}
    html = bleach.clean(html, tags=tags, attributes={"code": ["class"], "span": ["class"]}, strip=True)
    if inline and html.startswith("<p>") and html.endswith("</p>") and html.count("<p>") == 1:
        html = html[3:-4]
    return html


def frozen_profile(assessment) -> dict:
    """The assessment's frozen proctoring profile (PRC-01) plus the org's integrity weights at start."""
    from apps.assessments.models import AssessmentProctoring
    from apps.org.models import DEFAULT_PROCTORING, OrgSettings

    prof = AssessmentProctoring.objects.filter(assessment=assessment).first()
    org = OrgSettings.get_cached()
    if prof is not None:
        data = prof.as_dict()
    else:
        data = dict(DEFAULT_PROCTORING)
        data.update({k: v for k, v in (org.proctoring_defaults or {}).items() if k in DEFAULT_PROCTORING})
        data.setdefault("max_focus_events", org.max_focus_events)
    try:
        data["max_focus_events"] = max(1, min(10, int(data.get("max_focus_events") or org.max_focus_events)))
    except (TypeError, ValueError):
        data["max_focus_events"] = org.max_focus_events
    data["integrity_weights"] = dict(org.integrity_weights or {})
    return data


def remaining_ms(attempt) -> int:
    return max(0, int((attempt.deadline_at - timezone.now()).total_seconds() * 1000))


def _aqs(attempt) -> list[AttemptQuestion]:
    return list(AttemptQuestion.objects.filter(attempt=attempt)
                .select_related("question", "assessment_question").order_by("sequence"))


def _aq(attempt, seq) -> AttemptQuestion:
    try:
        seq = int(seq)
    except (TypeError, ValueError):
        raise RunnerError("bad_question", 400)
    aq = (AttemptQuestion.objects.filter(attempt=attempt, sequence=seq)
          .select_related("question", "assessment_question").first())
    if aq is None:
        raise RunnerError("bad_question", 404)
    return aq


def _per_question_on(attempt) -> bool:
    p = attempt.proctoring or {}
    return bool(P.layer_on(p, 4) and p.get("per_question_timer"))


def _no_back(attempt) -> bool:
    p = attempt.proctoring or {}
    return bool(P.layer_on(p, 4) and p.get("no_back_navigation"))


def _question_limit_sec(attempt, aq, total: int) -> int:
    if aq.assessment_question.time_limit_sec:
        return int(aq.assessment_question.time_limit_sec)
    duration = int(attempt.assessment.duration_min or 30) * 60
    return max(30, duration // max(1, total))


def is_coding(aq) -> bool:
    return aq.question.type == QuestionType.CODING or aq.assessment_question.section == "coding"


# --------------------------------------------------------------------------- start (TST-02, TST-04, PRC-07)
def start_attempt(invitation, *, ip: str | None = None) -> Attempt:
    """Create the one attempt of this invitation (TST-06) with its frozen order; idempotent."""
    from apps.assessments.models import Invitation
    from apps.hiring.models import ApplicationStatus

    now = timezone.now()
    with transaction.atomic():
        inv = Invitation.objects.select_for_update(of=("self",)).select_related("assessment", "application").get(
            pk=invitation.pk)
        existing = Attempt.objects.filter(invitation=inv).first()
        if existing is not None:
            return existing
        if inv.status != InvitationStatus.PENDING:
            raise RunnerError("not_available", 409, _("This assessment can no longer be started."))
        if inv.expires_at <= now:
            raise RunnerError("expired", 410, _("This invitation has expired."))
        assessment = inv.assessment
        items = list(AssessmentQuestion.objects.filter(assessment=assessment).select_related("question")
                     .order_by("section", "sequence"))
        if not items:
            raise RunnerError("empty", 409, _("This assessment has no questions yet."))
        profile = frozen_profile(assessment)
        shuffle = bool(P.layer_on(profile, 4) and profile.get("shuffle", True))
        rng = random.SystemRandom()
        mcq = [it for it in items if not (it.section == "coding" or it.question.type == QuestionType.CODING)]
        coding = [it for it in items if it not in mcq]
        if shuffle:
            rng.shuffle(mcq)
            rng.shuffle(coding)
        ordered = mcq + coding
        option_orders = {}
        for it in mcq:
            ids = [o["id"] for o in _content(it)["options"]]
            if shuffle and it.question.type != QuestionType.TRUE_FALSE:
                rng.shuffle(ids)
            option_orders[str(it.question_id)] = ids
        attempt = Attempt.objects.create(
            invitation=inv, assessment=assessment, candidate_id=inv.candidate_id, started_at=now,
            deadline_at=now + timedelta(minutes=int(assessment.duration_min or 30)),
            question_order=[str(it.question_id) for it in ordered], option_orders=option_orders, current_seq=1,
            proctoring=profile, start_ip=ip or None, last_ip=ip or None,
            proctoring_status=ProctoringStatus.ACTIVE if P.needs_system_check(profile) else ProctoringStatus.NONE)
        AttemptQuestion.objects.bulk_create([
            AttemptQuestion(attempt=attempt, question_id=it.question_id, assessment_question=it, sequence=i + 1)
            for i, it in enumerate(ordered)])
        inv.status = InvitationStatus.IN_PROGRESS
        inv.save(update_fields=["status", "updated_at"])
        app = inv.application
        if app is not None and app.status in (ApplicationStatus.ASSESSMENT_SENT, ApplicationStatus.SCANNED,
                                              ApplicationStatus.ADDED):
            app.status = ApplicationStatus.IN_PROGRESS
            app.status_changed_at = now
            app.save(update_fields=["status", "status_changed_at", "updated_at"])
        _sync_index(inv)
    return attempt


def record_environment(attempt, *, screen_count=None, second_monitor_detectable=None) -> None:
    """PRC-05: remember whether a second monitor can be detected on this browser (report says so if not)."""
    env = dict((attempt.proctoring or {}).get("environment") or {})
    if screen_count is not None:
        env["screen_count"] = screen_count
    if second_monitor_detectable is not None:
        env["second_monitor_detectable"] = bool(second_monitor_detectable)
    attempt.proctoring = {**(attempt.proctoring or {}), "environment": env}
    attempt.save(update_fields=["proctoring", "updated_at"])
    if screen_count and int(screen_count) > 1 and (attempt.proctoring or {}).get("detect_second_monitor", True):
        record_event(attempt, "second_monitor", layer=1, detail={"screens": int(screen_count), "at": "start"})


# --------------------------------------------------------------------------- sessions (ACH-04, PRC-06)
def open_session(attempt, *, prev_key: str = "", ip=None, user_agent: str = "", fingerprint: str = "",
                 screen_count=None) -> tuple[AttemptSession, bool]:
    """Resume this tab's session or take over. Returns (session, replaced_another)."""
    now = timezone.now()
    with transaction.atomic():
        locked = Attempt.objects.select_for_update().get(pk=attempt.pk)
        current = None
        if locked.active_session_key:
            current = AttemptSession.objects.filter(attempt=locked, session_key=locked.active_session_key,
                                                    ended_at__isnull=True).first()
        if current is not None and prev_key and prev_key == current.session_key:
            current.last_seen_at = now
            current.ip = ip or current.ip
            current.save(update_fields=["last_seen_at", "ip", "updated_at"])
            attempt.active_session_key = locked.active_session_key
            return current, False
        replaced = False
        if current is not None:
            current.ended_at = now
            current.end_reason = "replaced"
            current.save(update_fields=["ended_at", "end_reason", "updated_at"])
            replaced = bool(current.last_seen_at and now - current.last_seen_at < SESSION_STALE)
        sess = AttemptSession.objects.create(
            attempt=locked, session_key=uuid.uuid4().hex, ip=ip or None, user_agent=(user_agent or "")[:400],
            device_fingerprint=(fingerprint or "")[:128],
            screen_count=int(screen_count) if str(screen_count or "").isdigit() else None,
            started_at=now, last_seen_at=now)
        locked.active_session_key = sess.session_key
        locked.save(update_fields=["active_session_key", "updated_at"])
        attempt.active_session_key = sess.session_key
    if replaced:
        record_event(attempt, "session_replaced", layer=1, question_seq=attempt.current_seq,
                     detail={"previous_session": str(current.pk), "new_session": str(sess.pk)})
    return sess, replaced


def guard(attempt, session_key: str, ip=None) -> AttemptSession | None:
    """Every runner API call: single active session, IP change, last seen."""
    if not session_key or session_key != attempt.active_session_key:
        raise RunnerError("session_replaced", 409, _("This test was opened in another window or device."))
    if ip and attempt.last_ip and ip != attempt.last_ip:
        record_event(attempt, "ip_change", layer=1, question_seq=attempt.current_seq,
                     detail={"from": attempt.last_ip, "to": ip})
    if ip and ip != attempt.last_ip:
        attempt.last_ip = ip
        Attempt.objects.filter(pk=attempt.pk).update(last_ip=ip)
    now = timezone.now()
    AttemptSession.objects.filter(attempt=attempt, session_key=session_key).filter(
        last_seen_at__lt=now - timedelta(seconds=20)).update(last_seen_at=now)
    return None


def ensure_time(attempt) -> bool:
    """Auto-submit at zero (TST-03). Returns True while the attempt is still open."""
    if attempt.is_open and timezone.now() > attempt.deadline_at + GRACE:
        _finalize(attempt, "timeout")
        attempt.refresh_from_db()
    return attempt.is_open


def _require_open(attempt):
    if not attempt.is_open:
        raise RunnerError("submitted", 409, _("This test has already been submitted."))
    if not ensure_time(attempt):
        raise RunnerError("time_up", 410, _("Time is up. Your answers have been submitted."))


def _require_not_paused(attempt):
    if attempt.proctoring_status == ProctoringStatus.PAUSED:
        raise RunnerError("paused", 423, _("The test is paused until monitoring is restored."))


# --------------------------------------------------------------------------- state and navigation
def _lock_expired(attempt, aqs) -> None:
    if not _per_question_on(attempt):
        return
    now = timezone.now()
    ids = [aq.pk for aq in aqs if aq.deadline_at and not aq.locked and now > aq.deadline_at + GRACE]
    if ids:
        AttemptQuestion.objects.filter(pk__in=ids).update(locked=True)
        for aq in aqs:
            if aq.pk in ids:
                aq.locked = True


def _answered_map(attempt) -> dict:
    out = {str(a.question_id): bool(a.selected) for a in Answer.objects.filter(attempt=attempt)}
    for qid in CodingSubmission.objects.filter(attempt=attempt).values_list("question_id", flat=True):
        out[str(qid)] = True
    return out


def palette(attempt, aqs=None) -> list[dict]:
    aqs = aqs if aqs is not None else _aqs(attempt)
    _lock_expired(attempt, aqs)
    answered = _answered_map(attempt)
    return [{"seq": aq.sequence, "section": "coding" if is_coding(aq) else "mcq",
             "answered": answered.get(str(aq.question_id), False), "marked": aq.marked_for_review,
             "locked": aq.locked} for aq in aqs]


def state(attempt) -> dict:
    p = attempt.proctoring or {}
    aqs = _aqs(attempt)
    return {
        "attempt_id": str(attempt.pk), "status": attempt.status, "remaining_ms": remaining_ms(attempt),
        "deadline": attempt.deadline_at.isoformat(), "current_seq": attempt.current_seq, "total": len(aqs),
        "palette": palette(attempt, aqs), "session_key": attempt.active_session_key,
        "focus_events": attempt.focus_events, "focus_limit": int(p.get("max_focus_events") or 3),
        "paused": attempt.proctoring_status == ProctoringStatus.PAUSED, "paused_reason": attempt.paused_reason,
        "no_back": _no_back(attempt), "per_question_timer": _per_question_on(attempt),
    }


def sync(attempt) -> dict:
    ensure_time(attempt)
    return {"status": attempt.status, "remaining_ms": remaining_ms(attempt) if attempt.is_open else 0,
            "focus_events": attempt.focus_events,
            "paused": attempt.proctoring_status == ProctoringStatus.PAUSED, "paused_reason": attempt.paused_reason}


def serve(attempt, seq) -> dict:
    """Navigate to question `seq` and return its payload (PRC-08..10 enforced here)."""
    _require_open(attempt)
    aqs = _aqs(attempt)
    try:
        seq = int(seq)
    except (TypeError, ValueError):
        raise RunnerError("bad_question", 400)
    if seq < 1 or seq > len(aqs):
        raise RunnerError("bad_question", 404)
    _lock_expired(attempt, aqs)
    now = timezone.now()
    target = aqs[seq - 1]
    if _no_back(attempt):
        if seq < attempt.current_seq:
            raise RunnerError("no_back", 409, _("Going back is not allowed in this test."))
        if seq > attempt.current_seq + 1:
            raise RunnerError("in_order", 409, _("Questions must be answered in order."))
        if seq > attempt.current_seq:
            AttemptQuestion.objects.filter(attempt=attempt, sequence__lt=seq, locked=False).update(locked=True)
            for aq in aqs[:seq - 1]:
                aq.locked = True
        if target.locked:
            raise RunnerError("question_locked", 409, _("This question is closed."))
    fields = []
    if target.served_at is None:
        target.served_at = now
        fields.append("served_at")
        if _per_question_on(attempt):
            target.deadline_at = now + timedelta(seconds=_question_limit_sec(attempt, target, len(aqs)))
            fields.append("deadline_at")
    if fields:
        target.save(update_fields=[*fields, "updated_at"])
    if attempt.current_seq != seq:
        attempt.current_seq = seq
        Attempt.objects.filter(pk=attempt.pk).update(current_seq=seq)
    return question_payload(attempt, target)


def question_payload(attempt, aq) -> dict:
    item = aq.assessment_question
    item.question = aq.question
    content = _content(item)
    data = {
        "seq": aq.sequence, "question_id": str(aq.question_id), "type": content["type"],
        "section": "coding" if is_coding(aq) else "mcq", "points": float(item.points or 0),
        "marked": aq.marked_for_review, "locked": aq.locked, "title": content.get("title") or "",
        "text_html": render_text(content["text"]),
        "question_remaining_ms": (max(0, int((aq.deadline_at - timezone.now()).total_seconds() * 1000))
                                  if aq.deadline_at else None),
    }
    if data["section"] == "coding":
        data.update(coding_payload(attempt, aq))
        return data
    opts = {o["id"]: o for o in content["options"]}
    order = [oid for oid in (attempt.option_orders or {}).get(str(aq.question_id), []) if oid in opts]
    order += [oid for oid in opts if oid not in order]
    ans = Answer.objects.filter(attempt=attempt, question_id=aq.question_id).first()
    data["multi"] = content["type"] == QuestionType.MCQ_MULTI
    data["options"] = [{"id": oid, "html": render_text(opts[oid]["text"], inline=True)} for oid in order]
    data["selected"] = [str(s) for s in (ans.selected if ans else [])]
    return data


# --------------------------------------------------------------------------- answers (TST-05, ACH-05)
def save_answer(attempt, seq, selected, time_ms=None) -> dict:
    _require_open(attempt)
    _require_not_paused(attempt)
    aq = _aq(attempt, seq)
    if is_coding(aq):
        raise RunnerError("bad_question", 400)
    _lock_expired(attempt, [aq])
    if aq.locked:
        raise RunnerError("question_locked", 409, _("Time for this question has ended."))
    if _no_back(attempt) and aq.sequence != attempt.current_seq:
        raise RunnerError("no_back", 409, _("Going back is not allowed in this test."))
    item = aq.assessment_question
    item.question = aq.question
    content = _content(item)
    valid = {o["id"] for o in content["options"]}
    if not isinstance(selected, list) or len(selected) > len(valid):
        raise RunnerError("bad_answer", 400)
    chosen = []
    for s in selected:
        s = str(s)
        if s not in valid:
            raise RunnerError("bad_answer", 400)
        if s not in chosen:
            chosen.append(s)
    if content["type"] != QuestionType.MCQ_MULTI and len(chosen) > 1:
        raise RunnerError("bad_answer", 400)
    now = timezone.now()
    first = False
    for _attempt_no in range(2):
        try:
            with transaction.atomic():
                ans, created = Answer.objects.select_for_update().get_or_create(
                    attempt=attempt, question_id=aq.question_id, defaults={"selected": chosen})
                if not created and sorted(str(x) for x in (ans.selected or [])) != sorted(chosen):
                    ans.selected = chosen
                    ans.change_count = (ans.change_count or 0) + 1
                if chosen and ans.first_answered_at is None:
                    ans.first_answered_at = now
                    first = True
                ans.answered_at = now if chosen else None
                if time_ms is not None:
                    try:
                        spent = int(time_ms)
                    except (TypeError, ValueError):
                        spent = 0
                    cap = int((now - attempt.started_at).total_seconds() * 1000)
                    ans.time_spent_ms = max(ans.time_spent_ms or 0, min(max(0, spent), cap))
                ans.save()
            break
        except IntegrityError:
            continue
    AttemptQuestion.objects.filter(pk=aq.pk).update(answered_at=now if chosen else None)
    if (first and aq.served_at and aq.question.difficulty in (Difficulty.MEDIUM, Difficulty.HARD)
            and (now - aq.served_at).total_seconds() < FAST_ANSWER_SECONDS):
        record_event(attempt, "fast_answer", layer=4, question_seq=aq.sequence,
                     detail={"ms": int((now - aq.served_at).total_seconds() * 1000),
                             "difficulty": aq.question.difficulty})
    return {"ok": True, "seq": aq.sequence, "answered": bool(chosen), "saved_at": now.isoformat()}


def set_mark(attempt, seq, marked: bool) -> dict:
    _require_open(attempt)
    aq = _aq(attempt, seq)
    AttemptQuestion.objects.filter(pk=aq.pk).update(marked_for_review=bool(marked))
    return {"ok": True, "seq": aq.sequence, "marked": bool(marked)}


def submit(attempt, reason: str = "manual"):
    if not attempt.is_open:
        return None
    ensure_time(attempt)
    if not attempt.is_open:
        return None
    return _finalize(attempt, reason)


# --------------------------------------------------------------------------- events (PRD 8.9)
def record_event(attempt, type: str, *, layer: int, question_seq=None, detail=None, snapshot_path="",  # noqa: A002
                 client_ts=None, client_event_id: str = "") -> ProctoringEvent:
    spec = P.EVENT_SPECS.get(type, (layer, "low"))
    cid = (client_event_id or "")[:64]
    if cid:
        dup = ProctoringEvent.objects.filter(attempt=attempt, client_event_id=cid).first()
        if dup is not None:
            dup._duplicate = True
            return dup
    try:
        with transaction.atomic():
            ev = ProctoringEvent.objects.create(
                attempt=attempt, layer=max(1, min(4, int(layer or spec[0]))), type=type[:40], severity=spec[1],
                question_seq=question_seq if isinstance(question_seq, int) and 0 < question_seq < 1000 else None,
                detail=P.clean_detail(detail or {}), snapshot_path=snapshot_path or "",
                client_ts=client_ts if client_ts is not None and not isinstance(client_ts, (str, int, float))
                else P.parse_client_ts(client_ts), client_event_id=cid)
    except IntegrityError:
        ev = ProctoringEvent.objects.get(attempt=attempt, client_event_id=cid)
        ev._duplicate = True
        return ev
    ev._duplicate = False
    return ev


def ingest_events(attempt, events) -> dict:
    """Batch from the browser (deduped by client id). Enforces the focus limit server-side (ACH-02)."""
    if not isinstance(events, list):
        raise RunnerError("bad_events", 400)
    profile = attempt.proctoring or {}
    accepted = duplicates = focus_new = 0
    for e in events[:50]:
        if not isinstance(e, dict):
            continue
        etype = str(e.get("type") or "")
        if etype in P.SERVER_ONLY or not P.event_allowed(profile, etype):
            continue
        if etype == "second_monitor" and not profile.get("detect_second_monitor", True):
            continue
        seq = e.get("seq")
        ev = record_event(attempt, etype, layer=P.EVENT_SPECS[etype][0],
                          question_seq=int(seq) if str(seq or "").isdigit() else None,
                          detail=e.get("detail"), client_ts=e.get("ts"),
                          client_event_id=str(e.get("id") or "")[:64])
        if ev._duplicate:
            duplicates += 1
            continue
        accepted += 1
        if etype in P.FOCUS_TYPES:
            focus_new += 1
    submitted = False
    if focus_new and attempt.is_open:
        Attempt.objects.filter(pk=attempt.pk).update(focus_events=F("focus_events") + focus_new)
        attempt.refresh_from_db(fields=["focus_events"])
        limit = int(profile.get("max_focus_events") or 3)
        if P.layer_on(profile, 1) and attempt.focus_events >= limit:
            _finalize(attempt, "focus_limit")
            submitted = True
    return {"accepted": accepted, "duplicates": duplicates, "focus_events": attempt.focus_events,
            "focus_limit": int(profile.get("max_focus_events") or 3), "submitted": submitted or not attempt.is_open}


# --------------------------------------------------------------------------- coding (COD-07..13, PRD 8.8)
def coding_languages(question) -> list[str]:
    try:
        prob = question.coding
    except Exception:  # noqa: BLE001 - CodingProblem missing
        return ["python"]
    langs = [lng for lng in (prob.allowed_languages or []) if lng in LANG_LABELS]
    return langs or [prob.reference_language if prob.reference_language in LANG_LABELS else "python"]


def _draft_key(attempt_id, question_id) -> str:
    return f"cdraft:{_schema()}:{attempt_id}:{question_id}"


def _runs_key(attempt_id, question_id) -> str:
    return f"cruns:{_schema()}:{attempt_id}:{question_id}"


def _ttl(attempt) -> int:
    return max(3600, int((attempt.deadline_at - timezone.now()).total_seconds()) + 86400)


def get_draft(attempt, question_id) -> dict | None:
    return cache.get(_draft_key(attempt.pk, question_id))


def save_draft(attempt, seq, language: str, source: str) -> dict:
    """COD-07 / PRD 8.8: the latest editor content lives in the cache (not the database) until the deadline."""
    _require_open(attempt)
    aq = _aq(attempt, seq)
    if not is_coding(aq):
        raise RunnerError("bad_question", 400)
    _check_source(aq, language, source)
    now = timezone.now()
    cache.set(_draft_key(attempt.pk, aq.question_id), {"language": language, "source": source,
                                                      "saved_at": now.isoformat()}, _ttl(attempt))
    return {"ok": True, "saved_at": now.isoformat()}


def _check_source(aq, language, source) -> None:
    if language not in coding_languages(aq.question):
        raise RunnerError("bad_language", 400, _("This language is not allowed for this question."))
    if not isinstance(source, str) or len(source.encode("utf-8")) > SOURCE_MAX_BYTES:
        raise RunnerError("too_large", 413, _("Code is limited to 64 KB."))


def _check_code_action(attempt, aq) -> None:
    _require_open(attempt)
    _require_not_paused(attempt)
    if not is_coding(aq):
        raise RunnerError("bad_question", 400)
    _lock_expired(attempt, [aq])
    if aq.locked:
        raise RunnerError("question_locked", 409, _("Time for this question has ended."))


def _starter(question) -> dict:
    return {s.language: s.code for s in question.starter_codes.all()}


def coding_payload(attempt, aq) -> dict:
    q = aq.question
    try:
        prob = q.coding
    except Exception:  # noqa: BLE001
        prob = None
    langs = coding_languages(q)
    visible = list(q.test_cases.filter(visibility="visible").order_by("sequence"))
    sub = CodingSubmission.objects.filter(attempt=attempt, question=q).first()
    draft = get_draft(attempt, q.pk) or {}
    runs_used = cache.get(_runs_key(attempt.pk, q.pk), 0) or 0
    return {
        "languages": [{"code": lng, "label": LANG_LABELS[lng], "monaco": MONACO_IDS[lng]} for lng in langs],
        "starter": _starter(q),
        "draft": draft if draft.get("language") in langs else None,
        "input_format_html": render_text(prob.input_format) if prob and prob.input_format else "",
        "output_format_html": render_text(prob.output_format) if prob and prob.output_format else "",
        "constraints_html": render_text(prob.constraints) if prob and prob.constraints else "",
        "time_limit_ms": prob.time_limit_ms if prob else 2000, "memory_mb": prob.memory_mb if prob else 256,
        "examples": [{"input": c.input, "output": c.expected_output, "explanation": c.explanation}
                     for c in visible],
        "runs_left": max(0, MAX_RUNS - runs_used),
        "submits_left": max(0, MAX_SUBMITS - (sub.submit_count if sub else 0)),
        "submission": submission_status(sub),
    }


def submission_status(sub) -> dict | None:
    """What the candidate may see: graded and how many hidden cases passed — never the hidden inputs (COD-09)."""
    if sub is None:
        return None
    return {"id": str(sub.pk), "status": sub.status, "passed": sub.passed_cases, "total": sub.total_cases,
            "compile_error": bool(sub.compile_output) and sub.passed_cases == 0 and sub.status == "graded",
            "submit_count": sub.submit_count, "submitted_at": sub.submitted_at.isoformat()}


def queue_run(attempt, seq, language: str, source: str) -> dict:
    """COD-08: visible cases only, up to 10 per question, result cached 10 minutes, never stored."""
    aq = _aq(attempt, seq)
    _check_code_action(attempt, aq)
    _check_source(aq, language, source)
    key = _runs_key(attempt.pk, aq.question_id)
    used = cache.get(key, 0) or 0
    if used >= MAX_RUNS:
        raise RunnerError("run_limit", 429, _("You have used all %(n)s runs for this question.") % {"n": MAX_RUNS})
    cache.set(key, used + 1, _ttl(attempt))
    cache.set(_draft_key(attempt.pk, aq.question_id), {"language": language, "source": source,
                                                      "saved_at": timezone.now().isoformat()}, _ttl(attempt))
    run_id = uuid.uuid4().hex
    cache.set(f"crun:{run_id}", {"status": "queued", "attempt_id": str(attempt.pk), "seq": aq.sequence,
                                 "question_id": str(aq.question_id)}, RUN_RESULT_TTL)
    cache.set(f"crunsrc:{run_id}", {"language": language, "source": source}, RUN_RESULT_TTL)
    from apps.testing.tasks import run_code_task

    schema = _schema()
    transaction.on_commit(lambda: run_code_task.delay(schema, run_id))
    return {"run_id": run_id, "status": "queued", "runs_left": MAX_RUNS - used - 1}


def run_result(attempt, run_id: str) -> dict | None:
    job = cache.get(f"crun:{run_id}")
    if not job or job.get("attempt_id") != str(attempt.pk):
        return None
    return {k: v for k, v in job.items() if k != "attempt_id"}


def _status(value: str) -> str:
    value = (value or "").lower()
    return value if value in CaseStatus.values else CaseStatus.RUNTIME_ERROR


def execute_run(run_id: str) -> dict | None:
    """Worker side of a Run (inside schema_context). Pushes the result to the browser."""
    from apps.ai.judge0 import run_cases
    from apps.assessments.models import Question

    job = cache.get(f"crun:{run_id}")
    src = cache.get(f"crunsrc:{run_id}")
    if not job or not src:
        return None
    q = Question.objects.filter(pk=job["question_id"]).first()
    if q is None:
        return None
    try:
        prob = q.coding
        tl, mem = prob.time_limit_ms, prob.memory_mb
    except Exception:  # noqa: BLE001
        tl, mem = 2000, 256
    cases = list(q.test_cases.filter(visibility="visible").order_by("sequence"))
    try:
        results = run_cases(src["language"], src["source"], cases, tl, mem)
    except Exception:  # noqa: BLE001
        log.exception("run failed run=%s", run_id)
        key = _runs_key(job["attempt_id"], job["question_id"])
        cache.set(key, max(0, (cache.get(key, 1) or 1) - 1), 86400)
        job.update(status="error", message=_("The code runner is busy. Please try again in a moment."))
        cache.set(f"crun:{run_id}", job, RUN_RESULT_TTL)
        push(job["attempt_id"], {"kind": "run", "run_id": run_id, **{k: v for k, v in job.items()
                                                                       if k != "attempt_id"}})
        return job
    by_id = {str(getattr(r, "case_id", "")): r for r in results}
    out, compile_output = [], ""
    for i, c in enumerate(cases):
        r = by_id.get(str(c.pk)) or (results[i] if i < len(results) else None)
        if r is None:
            continue
        compile_output = compile_output or (getattr(r, "compile_output", "") or "")
        out.append({"n": i + 1, "passed": bool(r.passed), "status": _status(r.status), "input": c.input[:4000],
                    "expected": c.expected_output[:4000], "stdout": (r.stdout or "")[:4000],
                    "time_ms": r.time_ms, "memory_kb": r.memory_kb})
    job.update(status="done", cases=out, passed=sum(1 for c in out if c["passed"]), total=len(out),
               compile_output=compile_output[:4000])
    cache.set(f"crun:{run_id}", job, RUN_RESULT_TTL)
    push(job["attempt_id"], {"kind": "run", "run_id": run_id, **{k: v for k, v in job.items() if k != "attempt_id"}})
    return job


def queue_submit(attempt, seq, language: str, source: str, idempotency_key: str) -> dict:
    """COD-09: hidden cases, up to 5 per question, last Submit counts; idempotency key required."""
    aq = _aq(attempt, seq)
    _check_code_action(attempt, aq)
    _check_source(aq, language, source)
    idem = (idempotency_key or "").strip()
    if not idem or len(idem) > 64:
        raise RunnerError("idempotency_key_required", 400)
    ikey = f"cidem:{_schema()}:{attempt.pk}:{idem}"
    seen = cache.get(ikey)
    if seen:
        sub = CodingSubmission.objects.filter(pk=seen).first()
        if sub is not None:
            return {"submission": submission_status(sub), "submits_left": MAX_SUBMITS - sub.submit_count,
                    "replayed": True}
    now = timezone.now()
    with transaction.atomic():
        sub = CodingSubmission.objects.select_for_update().filter(attempt=attempt, question=aq.question).first()
        if sub is not None and sub.submit_count >= MAX_SUBMITS:
            raise RunnerError("submit_limit", 429,
                              _("You have used all %(n)s submits for this question.") % {"n": MAX_SUBMITS})
        if sub is None:
            sub = CodingSubmission(attempt=attempt, question=aq.question, submit_count=1)
        else:
            sub.submit_count += 1
            SubmissionTestResult.objects.filter(submission=sub).delete()
        sub.language, sub.source_code = language, source
        sub.status = SubmissionStatus.QUEUED
        sub.passed_weight = sub.total_weight = sub.points_earned = Decimal(0)
        sub.passed_cases = sub.total_cases = 0
        sub.compile_output = ""
        sub.auto_submitted = False
        sub.grade_attempts = 0
        sub.submitted_at = now
        sub.graded_at = None
        sub.save()
        AttemptQuestion.objects.filter(pk=aq.pk).update(answered_at=now)
    cache.set(ikey, str(sub.pk), _ttl(attempt))
    cache.set(_draft_key(attempt.pk, aq.question_id), {"language": language, "source": source,
                                                      "saved_at": now.isoformat()}, _ttl(attempt))
    _dispatch_grade(sub)
    return {"submission": submission_status(sub), "submits_left": MAX_SUBMITS - sub.submit_count,
            "replayed": False}


def _dispatch_grade(sub) -> None:
    from apps.testing.tasks import grade_submission_task

    schema, sid, count = _schema(), str(sub.pk), sub.submit_count
    transaction.on_commit(lambda: grade_submission_task.delay(schema, sid, count))


def grade_submission(sub, expected_count: int | None = None):
    """Worker side of a Submit (inside schema_context). COD-12 scoring; raises on Judge0 failure for retry."""
    from apps.ai.judge0 import run_cases

    if expected_count is not None and sub.submit_count != expected_count:
        return sub  # a newer Submit replaced this one; it has its own job
    q = sub.question
    try:
        prob = q.coding
        tl, mem = prob.time_limit_ms, prob.memory_mb
    except Exception:  # noqa: BLE001
        tl, mem = 2000, 256
    cases = list(q.test_cases.filter(visibility="hidden").order_by("sequence"))
    item = AssessmentQuestion.objects.filter(assessment_id=sub.attempt.assessment_id, question=q).first()
    points = Decimal(item.points if item else q.default_points or 0)
    CodingSubmission.objects.filter(pk=sub.pk).update(status=SubmissionStatus.RUNNING,
                                                      grade_attempts=F("grade_attempts") + 1)
    results = run_cases(sub.language, sub.source_code, cases, tl, mem) if cases else []
    by_id = {str(getattr(r, "case_id", "")): r for r in results}
    rows, passed_w, total_w, passed_n, compile_output, compile_error = [], Decimal(0), Decimal(0), 0, "", False
    for i, c in enumerate(cases):
        r = by_id.get(str(c.pk)) or (results[i] if i < len(results) else None)
        w = Decimal(c.weight or 0)
        total_w += w
        if r is None:
            rows.append(SubmissionTestResult(submission=sub, test_case=c, passed=False,
                                             status=CaseStatus.RUNTIME_ERROR))
            continue
        status = _status(r.status)
        if status == CaseStatus.COMPILE_ERROR:
            compile_error = True
            compile_output = compile_output or (getattr(r, "compile_output", "") or "")
        ok = bool(r.passed) and status == CaseStatus.ACCEPTED
        if ok:
            passed_w += w
            passed_n += 1
        rows.append(SubmissionTestResult(submission=sub, test_case=c, passed=ok, status=status,
                                         time_ms=r.time_ms, memory_kb=r.memory_kb,
                                         stdout=(r.stdout or "")[:65536]))
    earned = Decimal(0) if (compile_error or total_w == 0) else _q2(points * passed_w / total_w)
    with transaction.atomic():
        current = CodingSubmission.objects.select_for_update().get(pk=sub.pk)
        if expected_count is not None and current.submit_count != expected_count:
            return current
        SubmissionTestResult.objects.filter(submission=current).delete()
        SubmissionTestResult.objects.bulk_create(rows)
        current.status = SubmissionStatus.GRADED
        current.passed_weight, current.total_weight = _q2(passed_w), _q2(total_w)
        current.passed_cases, current.total_cases = (0 if compile_error else passed_n), len(cases)
        current.points_earned = earned
        current.compile_output = compile_output[:65536] if compile_error else ""
        current.graded_at = timezone.now()
        current.save()
    attempt = Attempt.objects.get(pk=current.attempt_id)
    if not attempt.is_open:
        try:
            from apps.testing.services.scoring import recompute_result

            recompute_result(attempt)
        except Exception:  # noqa: BLE001
            log.exception("recompute after grading failed attempt=%s", attempt.pk)
    seq = AttemptQuestion.objects.filter(attempt_id=current.attempt_id, question_id=current.question_id) \
        .values_list("sequence", flat=True).first()
    push(current.attempt_id, {"kind": "submission", "seq": seq, **(submission_status(current) or {})})
    return current


def mark_grading_failed(sub) -> None:
    CodingSubmission.objects.filter(pk=sub.pk).update(status=SubmissionStatus.PENDING_REGRADE)
    sub.refresh_from_db()
    try:
        from apps.testing.services.scoring import notify_grading_failed

        notify_grading_failed(sub)
    except Exception:  # noqa: BLE001
        log.exception("grading-failed notice failed submission=%s", sub.pk)
    seq = AttemptQuestion.objects.filter(attempt_id=sub.attempt_id, question_id=sub.question_id) \
        .values_list("sequence", flat=True).first()
    push(sub.attempt_id, {"kind": "submission", "seq": seq, **(submission_status(sub) or {})})


def flush_coding_drafts(attempt) -> None:
    """COD-09: at submission/deadline, submit the latest cached draft of every unsubmitted coding question."""
    submitted = set(CodingSubmission.objects.filter(attempt=attempt).values_list("question_id", flat=True))
    now = timezone.now()
    for aq in AttemptQuestion.objects.filter(attempt=attempt).select_related("question", "assessment_question"):
        if not is_coding(aq) or aq.question_id in submitted:
            continue
        draft = get_draft(attempt, aq.question_id) or {}
        source = draft.get("source") or ""
        language = draft.get("language") or ""
        if not source.strip() or language not in coding_languages(aq.question):
            continue
        if len(source.encode("utf-8")) > SOURCE_MAX_BYTES:
            continue
        sub = CodingSubmission.objects.create(
            attempt=attempt, question=aq.question, language=language, source_code=source,
            status=SubmissionStatus.QUEUED, submit_count=1, auto_submitted=True, submitted_at=now)
        _dispatch_grade(sub)


# --------------------------------------------------------------------------- realtime
def group_name(attempt_id) -> str:
    return f"attempt_{uuid.UUID(str(attempt_id)).hex}"


def push(attempt_id, data: dict) -> None:
    """Send to the candidate's websocket (Channels); polling is the fallback, so failures are ignored."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        layer = get_channel_layer()
        if layer is not None:
            async_to_sync(layer.group_send)(group_name(attempt_id), {"type": "attempt.message", "data": data})
    except Exception:  # noqa: BLE001
        log.debug("push failed attempt=%s", attempt_id)


# --------------------------------------------------------------------------- auto-submit overdue (TST-03)
def auto_submit_overdue(now=None) -> int:
    now = now or timezone.now()
    count = 0
    for attempt in Attempt.objects.filter(status="in_progress", deadline_at__lt=now - GRACE):
        try:
            _finalize(attempt, "timeout")
            count += 1
        except Exception:  # noqa: BLE001
            log.exception("auto-submit failed attempt=%s", attempt.pk)
    return count
