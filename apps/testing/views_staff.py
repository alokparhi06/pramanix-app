"""HR result screens: list and export (S62), result (S60, S63, S64), HR PDF (S61)."""
from __future__ import annotations

import csv
from datetime import datetime, time

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can_see_candidate, staff_required
from apps.audit.services import audit
from apps.core.storage import TenantStorage

from .models import Band, IntegrityLabel, ProctoringEvent, Result, SubmissionStatus
from .services.integrity import INTEGRITY_LABELS
from .services.report_context import build_report_context, fmt_duration
from .services.scoring import BAND_LABELS
from .services.stats import visible_results

PAGE_SIZE = 25
RECOMMENDATION_MAX = 4000
NOTE_MAX = 500
SNAPSHOT_URL_SECONDS = 120
SORTS = {
    "date": "attempt__submitted_at", "score": "percentage", "integrity": "integrity_score",
    "name": "attempt__invitation__org_candidate__name",
}
APP_STATUSES = ("submitted", "shortlisted", "rejected")


# --------------------------------------------------------------------------- helpers
def _get_result(request, attempt_id) -> Result:
    result = get_object_or_404(
        Result.objects.select_related("attempt__assessment__jd", "attempt__invitation__org_candidate",
                                      "attempt__invitation__application__jd", "recommended_by"),
        attempt_id=attempt_id)
    if not can_see_candidate(request.user, result.attempt.invitation.org_candidate):
        raise Http404
    return result


def _filtered(request):
    p = request.GET
    qs = visible_results(request.user).select_related(
        "attempt__assessment__jd", "attempt__invitation__org_candidate", "attempt__invitation__application__jd")
    f = {k: p.get(k, "").strip() for k in ("q", "jd", "status", "outcome", "band", "integrity", "from", "to",
                                             "sort")}
    if f["q"]:
        qs = qs.filter(Q(attempt__invitation__org_candidate__name__icontains=f["q"])
                       | Q(attempt__invitation__org_candidate__email__icontains=f["q"])
                       | Q(attempt__assessment__title__icontains=f["q"])
                       | Q(verification_id__iexact=f["q"]))
    if f["jd"]:
        try:
            qs = qs.filter(Q(attempt__invitation__application__jd_id=f["jd"]) | Q(attempt__assessment__jd_id=f["jd"]))
        except Exception:  # noqa: BLE001 — malformed uuid
            qs = qs.none()
    if f["status"] in APP_STATUSES:
        qs = qs.filter(attempt__invitation__application__status=f["status"])
    if f["outcome"] == "passed":
        qs = qs.filter(passed=True)
    elif f["outcome"] == "failed":
        qs = qs.filter(passed=False)
    elif f["outcome"] == "pending":
        qs = qs.filter(coding_pending=True)
    if f["band"] in Band.values:
        qs = qs.filter(band=f["band"])
    if f["integrity"] in IntegrityLabel.values:
        qs = qs.filter(integrity_label=f["integrity"])
    tz = timezone.get_current_timezone()
    d_from, d_to = parse_date(f["from"] or ""), parse_date(f["to"] or "")
    if d_from:
        qs = qs.filter(attempt__submitted_at__gte=timezone.make_aware(datetime.combine(d_from, time.min), tz))
    if d_to:
        qs = qs.filter(attempt__submitted_at__lte=timezone.make_aware(datetime.combine(d_to, time.max), tz))
    sort = f["sort"] or "-date"
    key = SORTS.get(sort.lstrip("-"))
    if not key:
        sort, key = "-date", SORTS["date"]
    qs = qs.order_by(("-" if sort.startswith("-") else "") + key, "-created_at")
    f["sort"] = sort
    return qs, f


def _jd_choices(user):
    from apps.hiring.models import JobDescription

    return JobDescription.objects.order_by("title").only("id", "title")


# --------------------------------------------------------------------------- list + export
@staff_required
def result_list(request):
    qs, f = _filtered(request)
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    sort_params = request.GET.copy()
    sort_params.pop("sort", None)
    sort_params.pop("page", None)
    base = sort_params.urlencode()
    sort_links = {}
    for col in SORTS:
        active = f["sort"].lstrip("-") == col
        desc = f["sort"].startswith("-")
        nxt = col if (active and desc) else f"-{col}"
        sort_links[col] = {"url": f"?{base + '&' if base else ''}sort={nxt}",
                           "dir": ("desc" if desc else "asc") if active else ""}
    return render(request, "results/list.html", {
        "page": page, "results": page.object_list, "f": f, "jds": _jd_choices(request.user),
        "querystring": params.urlencode(), "sort_links": sort_links,
        "bands": [(k, BAND_LABELS[k]) for k in Band.values],
        "integrity_labels": [(k, INTEGRITY_LABELS[k]) for k in IntegrityLabel.values],
        "app_statuses": [("submitted", _("Submitted")), ("shortlisted", _("Shortlisted")),
                         ("rejected", _("Rejected"))],
        "has_filters": any(f[k] for k in ("q", "jd", "status", "outcome", "band", "integrity", "from", "to")),
    })


def _csv_safe(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@staff_required
def result_export(request):
    """RES-03: CSV of the filtered list, same visibility rules as the screen."""
    qs, f = _filtered(request)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    resp["Content-Disposition"] = f'attachment; filename="results-{stamp}.csv"'
    resp.write("﻿")
    w = csv.writer(resp)
    w.writerow([_("Candidate"), _("Email"), _("Assessment"), _("Job description"), _("Submitted at"),
                _("Score %"), _("Band"), _("Result"), _("Integrity score"), _("Integrity"), _("Time used"),
                _("Application status"), _("Coding pending"), _("Verification ID")])
    count = 0
    for r in qs.iterator(chunk_size=500):
        inv = r.attempt.invitation
        app = inv.application
        jd = (app.jd if app else None) or r.attempt.assessment.jd
        submitted = timezone.localtime(r.attempt.submitted_at).strftime("%Y-%m-%d %H:%M") if r.attempt.submitted_at else ""
        w.writerow([_csv_safe(x) for x in (
            inv.org_candidate.name, inv.org_candidate.email, r.attempt.assessment.title, jd.title if jd else "",
            submitted, f"{r.percentage:.2f}", BAND_LABELS.get(r.band, r.band),
            _("Pass") if r.passed else _("Fail"), r.integrity_score,
            INTEGRITY_LABELS.get(r.integrity_label, r.integrity_label), fmt_duration(r.time_used_sec),
            app.get_status_display() if app else "", _("Yes") if r.coding_pending else _("No"), r.verification_id)])
        count += 1
    audit(request, "results.export", None, {"rows": count, "filters": {k: v for k, v in f.items() if v}},
          entity_type="results")
    return resp


# --------------------------------------------------------------------------- result page
@staff_required
def result_detail(request, attempt_id):
    result = _get_result(request, attempt_id)
    ctx = build_report_context(result)
    invitation = result.attempt.invitation
    ctx.update({
        "reissue_url": f"/assessments/invitations/{invitation.pk}/reissue/",
        "can_reissue": invitation.status != "superseded",
        "reference_photo": bool(result.attempt.reference_photo_path) and result.attempt.media_deleted_at is None,
        "regradable": {SubmissionStatus.ERROR, SubmissionStatus.PENDING_REGRADE, SubmissionStatus.QUEUED,
                       SubmissionStatus.RUNNING},
        "recommendation_max": RECOMMENDATION_MAX,
        "integrity_offset": round(282.7 - result.integrity_score / 100 * 282.7, 1),
    })
    return render(request, "results/detail.html", ctx)


@staff_required
@require_POST
def recommend(request, attempt_id):
    result = _get_result(request, attempt_id)
    text = (request.POST.get("recommendation") or "").strip()
    if len(text) > RECOMMENDATION_MAX:
        messages.error(request, _("The recommendation can be at most %(n)s characters.") % {"n": RECOMMENDATION_MAX})
        return redirect(reverse("results:detail", kwargs={"attempt_id": attempt_id}) + "#recommendation")
    if text != result.recommendation:
        result.recommendation = text
        result.recommended_by = request.user
        result.recommended_at = timezone.now()
        result.save(update_fields=["recommendation", "recommended_by", "recommended_at", "updated_at"])
        audit(request, "results.recommend", result, {"length": len(text)})
        messages.success(request, _("Recommendation saved."))
    return redirect(reverse("results:detail", kwargs={"attempt_id": attempt_id}) + "#recommendation")


@staff_required
@require_POST
def application_status(request, attempt_id):
    """Shortlist or reject the candidate's application for this JD, with a note (PRC-20: HR decides)."""
    from apps.hiring.models import ApplicationStatus

    result = _get_result(request, attempt_id)
    app = result.attempt.invitation.application
    action = request.POST.get("action", "")
    target = {"shortlist": ApplicationStatus.SHORTLISTED, "reject": ApplicationStatus.REJECTED}.get(action)
    url = reverse("results:detail", kwargs={"attempt_id": attempt_id})
    if app is None or target is None:
        messages.error(request, _("This result is not linked to a job application."))
        return redirect(url)
    if app.status not in (ApplicationStatus.SUBMITTED, ApplicationStatus.SHORTLISTED, ApplicationStatus.REJECTED):
        messages.error(request, _("The application cannot be changed from its current status."))
        return redirect(url)
    note = (request.POST.get("note") or "").strip()[:NOTE_MAX]
    before = app.status
    app.status, app.status_note, app.status_changed_at = target, note, timezone.now()
    app.save(update_fields=["status", "status_note", "status_changed_at", "updated_at"])
    audit(request, f"results.{action}", app, {"from": before, "to": target, "note": note,
                                               "attempt_id": str(attempt_id)})
    messages.success(request, _("Candidate shortlisted.") if action == "shortlist" else _("Candidate rejected."))
    return redirect(url)


@staff_required
@require_POST
def regrade(request, attempt_id, submission_id):
    """COD-15: HR triggers a regrade of a pending or failed coding submission."""
    from .models import CodingSubmission

    result = _get_result(request, attempt_id)
    sub = get_object_or_404(CodingSubmission, pk=submission_id, attempt_id=result.attempt_id)
    url = reverse("results:detail", kwargs={"attempt_id": attempt_id}) + "#coding"
    if sub.status == SubmissionStatus.GRADED:
        messages.info(request, _("This submission is already graded."))
        return redirect(url)
    try:
        from .tasks import grade_submission
    except ImportError:
        messages.error(request, _("Grading is not available right now. Please try again later."))
        return redirect(url)
    sub.status = SubmissionStatus.PENDING_REGRADE
    sub.save(update_fields=["status", "updated_at"])
    schema, sid = connection.schema_name, str(sub.pk)

    def dispatch():
        try:
            grade_submission.delay(schema, sid)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception("regrade dispatch failed submission=%s", sid)

    transaction.on_commit(dispatch)
    audit(request, "results.regrade", sub, {"attempt_id": str(attempt_id)})
    messages.success(request, _("Regrade started. The score updates when grading finishes."))
    return redirect(url)


@staff_required
def snapshot(request, attempt_id, event_id):
    """PRC-23: snapshots only via short-lived signed URLs, and every view is audited."""
    result = _get_result(request, attempt_id)
    ev = get_object_or_404(ProctoringEvent, pk=event_id, attempt_id=result.attempt_id)
    if not ev.snapshot_path or result.attempt.media_deleted_at:
        raise Http404
    audit(request, "results.snapshot_view", ev, {"attempt_id": str(attempt_id), "type": ev.type})
    resp = HttpResponseRedirect(TenantStorage().signed_url(ev.snapshot_path, SNAPSHOT_URL_SECONDS))
    resp["Cache-Control"] = "private, no-store"
    return resp


@staff_required
def reference_photo(request, attempt_id):
    result = _get_result(request, attempt_id)
    attempt = result.attempt
    if not attempt.reference_photo_path or attempt.media_deleted_at:
        raise Http404
    audit(request, "results.reference_photo_view", attempt, {})
    resp = HttpResponseRedirect(TenantStorage().signed_url(attempt.reference_photo_path, SNAPSHOT_URL_SECONDS))
    resp["Cache-Control"] = "private, no-store"
    return resp


@staff_required
def report_pdf(request, attempt_id):
    """RES-02 / S61: branded HR PDF; re-download returns the same file unless something changed."""
    from .services.reports import get_report_pdf

    result = _get_result(request, attempt_id)
    data, regenerated = get_report_pdf(result)
    audit(request, "results.pdf_download", result, {"regenerated": regenerated})
    name = "".join(c for c in result.attempt.invitation.org_candidate.name if c.isalnum() or c in " -_").strip()
    resp = HttpResponse(data, content_type="application/pdf")
    disposition = "inline" if request.GET.get("inline") else "attachment"
    resp["Content-Disposition"] = f'{disposition}; filename="{(name or "report").replace(" ", "-")}-{result.verification_id}.pdf"'
    return resp
