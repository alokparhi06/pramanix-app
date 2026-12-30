"""Staff dashboard: greeting, KPIs, pipeline funnel, recent results, integrity mix, getting-started checklist.

Uses apps.testing.services.stats.dashboard_stats(user) when the results module provides it; otherwise (or for
keys it does not return) computes basic counts here. Renders with empty states when nothing exists yet."""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models import Avg, Count
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.permissions import staff_required, visible_candidates

log = logging.getLogger("pramanix.org")


def _greeting() -> str:
    hour = timezone.localtime().hour
    if hour < 12:
        return _("Good morning")
    if hour < 17:
        return _("Good afternoon")
    return _("Good evening")


def _funnel_labels():
    return [
        ("added", _("Added")), ("scanned", _("Scanned")), ("assessment_sent", _("Assessment sent")),
        ("in_progress", _("In progress")), ("submitted", _("Submitted")), ("shortlisted", _("Shortlisted")),
        ("rejected", _("Rejected")),
    ]


def _result_url(result) -> str:
    try:
        return reverse("results:detail", kwargs={"attempt_id": result.attempt_id})
    except NoReverseMatch:
        pass
    try:
        return reverse("results:list")
    except NoReverseMatch:
        return ""


def basic_stats(user) -> dict:
    from apps.assessments.models import Assessment, Invitation
    from apps.hiring.models import Application, JobDescription, OrgCandidate
    from apps.testing.models import Attempt, Result

    now = timezone.now()
    since = now - timedelta(days=30)
    cands = visible_candidates(user, OrgCandidate.objects.filter(anonymised_at__isnull=True))
    cand_ids = cands.values("pk")
    invitations = Invitation.objects.filter(org_candidate__in=cand_ids)
    results = Result.objects.filter(attempt__invitation__org_candidate__in=cand_ids)
    apps_qs = Application.objects.filter(org_candidate__in=cand_ids)

    counts = dict(apps_qs.values_list("status").annotate(n=Count("id")))
    labels = _funnel_labels()
    peak = max([counts.get(k, 0) for k, _l in labels] + [1])
    funnel = [{"key": k, "label": lbl, "count": counts.get(k, 0), "pct": round(100 * counts.get(k, 0) / peak)}
              for k, lbl in labels]

    recent = []
    for r in results.select_related("attempt__invitation__org_candidate", "attempt__assessment").order_by(
            "-computed_at")[:6]:
        inv = r.attempt.invitation
        recent.append({"name": inv.org_candidate.name, "assessment": r.attempt.assessment.title,
                       "score": float(r.percentage), "band": r.band, "integrity": r.integrity_label,
                       "passed": r.passed, "when": r.computed_at, "url": _result_url(r)})

    integ = dict(results.filter(computed_at__gte=now - timedelta(days=90)).values_list("integrity_label")
                 .annotate(n=Count("id")))
    integ_total = sum(integ.values())
    integrity = [{"key": k, "label": lbl, "count": integ.get(k, 0),
                  "pct": round(100 * integ.get(k, 0) / integ_total, 1) if integ_total else 0}
                 for k, lbl in (("high", _("High")), ("medium", _("Medium")), ("low", _("Low")))]

    avg = results.filter(computed_at__gte=since).aggregate(a=Avg("percentage"))["a"]
    return {
        "open_jds": JobDescription.objects.filter(status="open").count(),
        "candidates": cands.count(),
        "candidates_30d": cands.filter(created_at__gte=since).count(),
        "sent_30d": invitations.filter(created_at__gte=since).count(),
        "in_progress": Attempt.objects.filter(invitation__org_candidate__in=cand_ids, status="in_progress").count(),
        "completed_30d": results.filter(computed_at__gte=since).count(),
        "avg_score": round(float(avg), 1) if avg is not None else None,
        "to_review": Assessment.objects.filter(status="review").count(),
        "funnel": funnel,
        "funnel_total": sum(f["count"] for f in funnel),
        "recent_results": recent,
        "integrity": integrity,
        "integrity_total": integ_total,
    }


def _adapt(extra: dict, stats: dict) -> None:
    """Fold apps.testing.services.stats.dashboard_stats() output into this view's shape."""
    if extra.get("avg_score") is not None:
        stats["avg_score"] = extra["avg_score"]
    if isinstance(extra.get("pass_rate"), int | float):
        stats["pass_rate"] = extra["pass_rate"]
    recent = extra.get("recent_results")
    if isinstance(recent, list) and recent:
        stats["recent_results"] = [{
            "name": r.get("candidate_name", ""), "assessment": r.get("assessment_title", ""),
            "score": r.get("percentage", 0), "band": r.get("band", ""), "integrity": r.get("integrity_label", ""),
            "passed": r.get("passed"), "when": r.get("submitted_at"), "url": r.get("url", ""),
            "coding_pending": r.get("coding_pending", False),
        } for r in recent[:6] if isinstance(r, dict)]
    pipeline = extra.get("pipeline")
    if isinstance(pipeline, dict) and pipeline:
        peak = max(list(pipeline.values()) + [1])
        for f in stats["funnel"]:
            f["count"] = int(pipeline.get(f["key"], f["count"]) or 0)
            f["pct"] = round(100 * f["count"] / peak)
        stats["funnel_total"] = sum(f["count"] for f in stats["funnel"])


def merged_stats(user) -> dict:
    stats = basic_stats(user)
    try:
        from apps.testing.services.stats import dashboard_stats
    except ImportError:
        return stats
    try:
        extra = dashboard_stats(user) or {}
        if isinstance(extra, dict):
            _adapt(extra, stats)
    except Exception:  # noqa: BLE001 - the dashboard must render even if the results module misbehaves
        log.exception("dashboard_stats failed")
    return stats


@staff_required
def dashboard(request):
    from .models import OrgSettings
    from .services import onboarding_steps

    org = OrgSettings.get_cached()
    stats = merged_stats(request.user)
    steps = onboarding_steps()
    done = sum(1 for s in steps if s["done"])
    first_name = (request.user.name or "").split(" ")[0]
    return render(request, "org/dashboard.html", {
        "org": org, "stats": stats, "steps": steps, "steps_done": done, "steps_total": len(steps),
        "steps_pct": round(100 * done / len(steps)), "show_checklist": done < len(steps),
        "greeting": _greeting(), "first_name": first_name, "today": timezone.localtime(),
    })
