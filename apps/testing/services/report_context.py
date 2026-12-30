"""Builds the data shown on the result page (S60, S63, S64) and in the HR PDF (S61). Read-only."""
from __future__ import annotations

from django.utils.translation import gettext as _

from .integrity import EVENT_LABELS, INTEGRITY_LABELS, NON_FLAG_TYPES, event_label, weights_for
from .scoring import BAND_LABELS, paper_items, question_content

LANG_LABELS = {"python": "Python", "javascript": "JavaScript", "java": "Java", "csharp": "C#"}
HLJS_CLASSES = {"python": "python", "javascript": "javascript", "java": "java", "csharp": "csharp"}


def section_label(key: str) -> str:
    return {"mcq": _("Multiple choice"), "coding": _("Coding")}.get(key, key)


def tone_for(pct) -> str:
    v = float(pct or 0)
    return "success" if v >= 80 else "info" if v >= 65 else "warning" if v >= 50 else "danger"


def integrity_tone(label: str) -> str:
    return {"high": "success", "medium": "warning", "low": "danger"}.get(label, "neutral")


def fmt_duration(seconds) -> str:
    seconds = int(seconds or 0)
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _questions(attempt):
    from apps.testing.models import Answer, CodingSubmission

    answers = {a.question_id: a for a in Answer.objects.filter(attempt=attempt)}
    subs = {s.question_id: s for s in CodingSubmission.objects.filter(attempt=attempt)
            .prefetch_related("results__test_case")}
    questions, coding = [], []
    for seq, item in enumerate(paper_items(attempt), start=1):
        content = question_content(item)
        if item.section == "coding" or content["type"] == "coding":
            sub = subs.get(item.question_id)
            cases = []
            if sub is not None:
                for r in sorted(sub.results.all(), key=lambda r: (r.test_case.sequence, str(r.test_case_id))):
                    cases.append({"result": r, "case": r.test_case})
            coding.append({
                "seq": seq, "item": item, "content": content, "submission": sub, "cases": cases,
                "points": item.points, "language": LANG_LABELS.get(sub.language, sub.language) if sub else "",
                "hljs": HLJS_CLASSES.get(sub.language, "plaintext") if sub else "plaintext",
            })
            continue
        ans = answers.get(item.question_id)
        selected = {str(s) for s in (ans.selected or [])} if ans else set()
        options = [{**o, "selected": o["id"] in selected} for o in content["options"]]
        questions.append({
            "seq": seq, "item": item, "content": content, "options": options, "points": item.points,
            "awarded": ans.points_awarded if ans and ans.points_awarded is not None else 0,
            "is_correct": ans.is_correct if ans else None, "skipped": not selected,
            "time_spent": fmt_duration((ans.time_spent_ms or 0) / 1000) if ans else "0:00",
            "change_count": ans.change_count if ans else 0,
        })
    return questions, coding


def _integrity(attempt, result):
    from apps.testing.models import ProctoringEvent

    weights = weights_for(attempt)
    events, snapshots = [], []
    for ev in ProctoringEvent.objects.filter(attempt=attempt).order_by("server_ts", "id"):
        offset = int((ev.server_ts - attempt.started_at).total_seconds()) if attempt.started_at else 0
        row = {"event": ev, "label": event_label(ev.type), "offset": fmt_duration(max(offset, 0)),
               "has_snapshot": bool(ev.snapshot_path) and attempt.media_deleted_at is None}
        if ev.type in NON_FLAG_TYPES:
            if row["has_snapshot"]:
                snapshots.append(row)
        else:
            events.append(row)
    flag_table = []
    for etype, count in sorted((result.integrity_flags or {}).items(), key=lambda kv: -kv[1]):
        counted = sum(1 for r in events if r["event"].type == etype and r["event"].counted)
        flag_table.append({"type": etype, "label": event_label(etype), "count": count, "counted": counted,
                           "weight": weights.get(etype, 0), "deducted": counted * weights.get(etype, 0)})
    return events, snapshots, flag_table


def build_report_context(result, *, for_pdf: bool = False) -> dict:
    attempt = result.attempt
    invitation = attempt.invitation
    application = invitation.application
    jd = (application.jd if application else None) or attempt.assessment.jd
    questions, coding = _questions(attempt)
    events, snapshots, flag_table = _integrity(attempt, result)
    sections = [{"key": k, "label": section_label(k), "tone": tone_for(v.get("pct")), **v}
                for k, v in (result.section_scores or {}).items()]
    skills = sorted(({"name": k, "tone": tone_for(v.get("pct")),
                      "band_label": BAND_LABELS.get(v.get("band"), ""), **v}
                     for k, v in (result.skill_scores or {}).items()), key=lambda s: -s.get("pct", 0))
    ctx = {
        "result": result, "attempt": attempt, "invitation": invitation, "candidate": invitation.org_candidate,
        "assessment": attempt.assessment, "application": application, "jd": jd,
        "band_label": BAND_LABELS.get(result.band, result.band), "score_tone": tone_for(result.percentage),
        "integrity_label_text": INTEGRITY_LABELS.get(result.integrity_label, result.integrity_label),
        "integrity_tone": integrity_tone(result.integrity_label),
        "time_used": fmt_duration(result.time_used_sec),
        "duration": fmt_duration(attempt.assessment.duration_min * 60),
        "sections": sections, "skills": skills, "questions": questions, "coding": coding,
        "events": events, "flag_table": flag_table,
        "similarity_flags": result.similarity_flags or [],
        "event_labels": EVENT_LABELS,
        "question_total": len(questions) + len(coding),
    }
    if not for_pdf:
        from apps.testing.models import AttemptSession

        ctx["snapshots"] = snapshots
        ctx["sessions"] = list(AttemptSession.objects.filter(attempt=attempt).order_by("started_at"))
    return ctx
