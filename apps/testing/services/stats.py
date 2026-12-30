"""Dashboard numbers for the org module's dashboard view. Respects HR visibility (ORG-04).

dashboard_stats(user) -> {
    "sent_this_month": int,           invitations sent since the 1st of this month
    "submitted_this_month": int,      results submitted since the 1st of this month
    "submitted_total": int,
    "avg_score": float | None,        mean percentage over all visible results
    "pass_rate": float | None,        % of visible results that passed
    "integrity": {"high": n, "medium": n, "low": n},
    "recent_results": [ {attempt_id, url, candidate_name, candidate_email, assessment_title, percentage, band,
                         passed, integrity_score, integrity_label, coding_pending, submitted_at} ] (8 newest),
    "pipeline": {application_status: count, ...}  every ApplicationStatus key present,
}
"""
from __future__ import annotations

from django.db.models import Avg, Count, Q
from django.urls import reverse
from django.utils import timezone


def visible_org_candidates(user):
    from apps.accounts.permissions import visible_candidates
    from apps.hiring.models import OrgCandidate

    return visible_candidates(user, OrgCandidate.objects.all())


def visible_results(user, qs=None):
    """Results whose candidate the user may see."""
    from apps.accounts.permissions import visible_candidates
    from apps.hiring.models import OrgCandidate
    from apps.testing.models import Result

    qs = Result.objects.all() if qs is None else qs
    allowed = visible_candidates(user, OrgCandidate.objects.all())
    if allowed.query.where:  # visible_candidates() returned a filtered queryset (HR sees own only)
        qs = qs.filter(attempt__invitation__org_candidate__in=allowed.values("pk"))
    return qs


def month_start():
    now = timezone.localtime()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def dashboard_stats(user) -> dict:
    from apps.assessments.models import Invitation
    from apps.hiring.models import Application, ApplicationStatus

    start = month_start()
    candidates = visible_org_candidates(user).values("pk")
    results = visible_results(user).select_related("attempt__invitation__org_candidate", "attempt__assessment")
    sent = Invitation.objects.filter(org_candidate__in=candidates, sent_at__gte=start).count()
    agg = results.aggregate(
        total=Count("id"), avg=Avg("percentage"), passed=Count("id", filter=Q(passed=True)),
        month=Count("id", filter=Q(attempt__submitted_at__gte=start)),
        high=Count("id", filter=Q(integrity_label="high")), medium=Count("id", filter=Q(integrity_label="medium")),
        low=Count("id", filter=Q(integrity_label="low")),
    )
    recent = []
    for r in results.order_by("-attempt__submitted_at", "-created_at")[:8]:
        oc = r.attempt.invitation.org_candidate
        recent.append({
            "attempt_id": r.attempt_id, "url": reverse("results:detail", kwargs={"attempt_id": r.attempt_id}),
            "candidate_name": oc.name, "candidate_email": oc.email, "assessment_title": r.attempt.assessment.title,
            "percentage": float(r.percentage), "band": r.band, "passed": r.passed,
            "integrity_score": r.integrity_score, "integrity_label": r.integrity_label,
            "coding_pending": r.coding_pending, "submitted_at": r.attempt.submitted_at,
        })
    pipeline = {s: 0 for s in ApplicationStatus.values}
    for row in (Application.objects.filter(org_candidate__in=candidates).values("status")
                .annotate(n=Count("id"))):
        pipeline[row["status"]] = row["n"]
    total = agg["total"] or 0
    return {
        "sent_this_month": sent,
        "submitted_this_month": agg["month"] or 0,
        "submitted_total": total,
        "avg_score": round(float(agg["avg"]), 1) if agg["avg"] is not None else None,
        "pass_rate": round(agg["passed"] * 100 / total, 1) if total else None,
        "integrity": {"high": agg["high"] or 0, "medium": agg["medium"] or 0, "low": agg["low"] or 0},
        "recent_results": recent,
        "pipeline": pipeline,
    }
