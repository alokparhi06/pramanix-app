"""Assessments: list, setup (S40 + S45), generating (S41), review / detail (S42), approve, duplicate."""
from __future__ import annotations

import json

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_POST

from apps.accounts.permissions import can_see_candidate, staff_required
from apps.audit.services import audit

from . import services
from .forms import ProctoringForm, SetupForm
from .invitations import stored_link
from .models import (
    Assessment,
    AssessmentProctoring,
    AssessmentStatus,
    DifficultyProfile,
    InvitationStatus,
    Purpose,
)
from .services import PROFILE_MIX, AssessmentError

PURPOSE_LABELS = {Purpose.JD_BASED: _l("JD-based"), Purpose.SKILL_BASED: _l("Skill-based"),
                  Purpose.TEMPLATE: _l("Template")}


def get_assessment(request, pk) -> Assessment:
    a = get_object_or_404(Assessment.objects.select_related("jd", "application", "org_candidate", "created_by"),
                          pk=pk)
    if not services.can_see_assessment(request.user, a):
        raise Http404
    return a


def is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


def toast_header(resp: HttpResponse, message: str, level: str = "success") -> HttpResponse:
    resp["HX-Trigger"] = json.dumps({"pmx:toast": {"message": str(message), "level": level}})
    return resp


def job_status_url(job) -> str:
    if job is None:
        return ""
    try:
        return reverse("ai:job_status", args=[job.pk])
    except NoReverseMatch:
        return ""


# ---------------------------------------------------------------- list

@staff_required
def assessment_list(request):
    qs = services.visible_assessments(request.user).select_related(
        "jd", "org_candidate", "created_by").annotate(
        inv_total=Count("invitations", distinct=True),
        inv_open=Count("invitations", filter=Q(invitations__status__in=[InvitationStatus.PENDING,
                                                                         InvitationStatus.IN_PROGRESS]),
                       distinct=True),
        inv_done=Count("invitations", filter=Q(invitations__status=InvitationStatus.SUBMITTED), distinct=True),
        n_items=Count("items", distinct=True),
    )
    purpose, status, q = request.GET.get("purpose", ""), request.GET.get("status", ""), request.GET.get("q", "").strip()
    if purpose in Purpose.values:
        qs = qs.filter(purpose=purpose)
    if status in AssessmentStatus.values:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(org_candidate__name__icontains=q) | Q(jd__title__icontains=q))
    page = Paginator(qs.order_by("-created_at"), 25).get_page(request.GET.get("page"))
    counts = dict(services.visible_assessments(request.user).values_list("status").annotate(n=Count("id")))
    return render(request, "assessments/list.html", {
        "page": page, "purpose": purpose, "status": status, "q": q,
        "purposes": [(v, PURPOSE_LABELS[v]) for v in Purpose.values],
        "statuses": AssessmentStatus.choices, "counts": counts, "purpose_labels": PURPOSE_LABELS,
    })


# ---------------------------------------------------------------- setup (S40, S45)

def _setup_source(request):
    """Resolve ?application= / ?candidate= / ?template= into (purpose, application, org_candidate, template)."""
    from apps.hiring.models import Application, OrgCandidate

    src = request.POST if request.method == "POST" else request.GET
    application = org_candidate = template = None
    if src.get("application"):
        application = get_object_or_404(Application.objects.select_related("jd", "org_candidate"),
                                        pk=src["application"])
        if not can_see_candidate(request.user, application.org_candidate):
            raise Http404
        purpose = Purpose.JD_BASED
    elif src.get("candidate"):
        org_candidate = get_object_or_404(OrgCandidate, pk=src["candidate"], anonymised_at__isnull=True)
        if not can_see_candidate(request.user, org_candidate):
            raise Http404
        purpose = Purpose.SKILL_BASED
    else:
        purpose = Purpose.TEMPLATE
    if src.get("template"):
        template = get_object_or_404(Assessment, pk=src["template"])
    return purpose, application, org_candidate, template


@staff_required
def _type_links(request) -> list[tuple[str, str, str]]:
    """(type, label, url) for the test-type switch; keeps ?application= / ?candidate= / ?template=."""
    q = request.GET.copy()
    out = []
    for t, label in (("mcq", _("MCQ only")), ("mixed", _("MCQ + Coding")), ("coding", _("Coding only"))):
        q["type"] = t
        out.append((t, label, f"{request.path}?{q.urlencode()}"))
    return out


def assessment_create(request):
    from apps.org.models import OrgSettings

    org = OrgSettings.get_cached()
    purpose, application, org_candidate, template = _setup_source(request)
    if application:
        rows, suggested = services.prefill_from_application(application)
        default_title = _("%(role)s · %(name)s") % {"role": application.jd.title,
                                                    "name": application.org_candidate.name}
    elif org_candidate:
        rows, suggested = services.prefill_from_candidate(org_candidate)
        default_title = _("Skills assessment · %(name)s") % {"name": org_candidate.name}
    else:
        rows, suggested, default_title = [], DifficultyProfile.MID, ""
    initial = {"title": default_title, "difficulty_profile": suggested, "duration_min": org.default_duration_min,
               "pass_threshold": org.default_pass_threshold, "negative_marking": org.negative_marking,
               "bank_mix_pct": org.bank_mix_pct,
               **{f"mix_{k}": v for k, v in PROFILE_MIX[DifficultyProfile.MID].items()}}
    proctoring_initial = services.proctoring_initial()
    if template is not None:
        rows = services.rows_from_json(template.skills)
        initial.update({"title": default_title or template.title, "language": template.language,
                        "difficulty_profile": template.difficulty_profile, "duration_min": template.duration_min,
                        "pass_threshold": template.pass_threshold, "negative_marking": template.negative_marking,
                        "bank_mix_pct": template.bank_mix_pct, "ai_instruction": template.ai_instruction,
                        **{f"mix_{k}": v for k, v in (template.difficulty_mix or {}).items()}})
        tp = AssessmentProctoring.objects.filter(assessment=template).first()
        if tp:
            proctoring_initial = tp.as_dict()
    test_type = request.GET.get("type", "mcq")
    if test_type not in services.TEST_TYPES:
        test_type = "mcq"
    if template is None:
        rows, extra_min = services.apply_test_type(rows, test_type)
        if extra_min:
            initial["duration_min"] = min(180, max(initial["duration_min"], 20) + extra_min)
    skill_errors: list[str] = []
    if request.method == "POST":
        form = SetupForm(request.POST)
        pform = ProctoringForm(request.POST, prefix="pr")
        rows, skill_errors = services.parse_skill_rows(request.POST.getlist("skill_name"),
                                                       request.POST.getlist("skill_mcq"),
                                                       request.POST.getlist("skill_coding"))
        if form.is_valid() and pform.is_valid() and not skill_errors:
            a = services.create_assessment(
                user=request.user, cleaned=form.cleaned_data, rows=rows, purpose=purpose, application=application,
                org_candidate=org_candidate, proctoring=pform.cleaned_data, template=template)
            audit(request, "assessments.create", a, {"purpose": purpose, "questions": a.question_count,
                                                     "coding": a.coding_count, "language": a.language})
            try:
                services.begin_generation(a, request.user)
            except Exception as exc:  # noqa: BLE001 - AIG-10: HR can retry or build from the bank
                a.generation_error = str(exc)[:500] or _("The AI service is not available.")
                a.save(update_fields=["generation_error", "updated_at"])
            return redirect("assessments:generating", pk=a.pk)
    else:
        form = SetupForm(initial=initial)
        pform = ProctoringForm(initial=proctoring_initial, prefix="pr")
    templates = Assessment.objects.filter(purpose=Purpose.TEMPLATE, status=AssessmentStatus.APPROVED)[:50]
    return render(request, "assessments/create.html", {
        "form": form, "pform": pform, "rows": rows, "skill_errors": skill_errors, "purpose": purpose,
        "test_type": test_type, "type_links": _type_links(request),
        "purpose_label": PURPOSE_LABELS[purpose], "application": application, "org_candidate": org_candidate,
        "template": template, "templates": templates, "suggested": suggested, "profile_mix": PROFILE_MIX,
        "experience": (application.org_candidate if application else org_candidate),
    })


@staff_required
def skill_suggest(request):
    q = request.GET.get("q", "").strip()[:60]
    if len(q) < 1:
        return JsonResponse({"items": []})
    try:
        items = services.skill_suggestions(q, 10)
    except Exception:  # noqa: BLE001 - suggestions are a convenience
        items = []
    return JsonResponse({"items": items})


# ---------------------------------------------------------------- generating (S41, AIG-10)

@staff_required
def generating(request, pk):
    a = get_assessment(request, pk)
    if a.status in (AssessmentStatus.REVIEW, AssessmentStatus.APPROVED, AssessmentStatus.ARCHIVED):
        return redirect("assessments:review", pk=a.pk)
    state = services.generation_state(a)
    return render(request, "assessments/generating.html", {"a": a, "state": state,
                                                           "job_url": job_status_url(state["job"])})


@staff_required
def generating_status(request, pk):
    a = get_assessment(request, pk)
    state = services.generation_state(a)
    if state["done"]:
        resp = HttpResponse("")
        resp["HX-Redirect"] = reverse("assessments:review", args=[a.pk])
        return resp
    return render(request, "assessments/_generating_steps.html", {"a": a, "state": state})


@staff_required
@require_POST
def generate_retry(request, pk):
    a = get_assessment(request, pk)
    if a.status not in (AssessmentStatus.DRAFT, AssessmentStatus.GENERATING):
        return redirect("assessments:review", pk=a.pk)
    audit(request, "assessments.generate_retry", a)
    try:
        services.begin_generation(a, request.user)
    except Exception as exc:  # noqa: BLE001
        a.generation_error = str(exc)[:500] or _("The AI service is not available.")
        a.save(update_fields=["generation_error", "updated_at"])
    return redirect("assessments:generating", pk=a.pk)


@staff_required
@require_POST
def generate_from_bank(request, pk):
    a = get_assessment(request, pk)
    if a.status not in (AssessmentStatus.DRAFT, AssessmentStatus.GENERATING):
        return redirect("assessments:review", pk=a.pk)
    n = services.build_from_bank(a, request.user)
    audit(request, "assessments.build_from_bank", a, {"added": n})
    if n < services.MIN_QUESTIONS:
        messages.warning(request, _("Only %(n)d matching bank questions were found. Add more before approving.")
                         % {"n": n})
    else:
        messages.success(request, _("The paper was built from your question bank."))
    return redirect("assessments:review", pk=a.pk)


# ---------------------------------------------------------------- review / detail (S42)

def paper_context(a: Assessment) -> dict:
    sections = services.paper_sections(a)
    total_items = sum(len(s["items"]) for s in sections)
    return {"a": a, "sections": sections, "frozen": a.is_frozen, "total_items": total_items,
            "total_points": sum(s["points"] for s in sections),
            "blockers": services.approval_blockers(a) if a.status == AssessmentStatus.REVIEW else []}


def render_paper(request, a: Assessment, *, toast: str = "", level: str = "success", retarget: bool = False):
    resp = render(request, "assessments/_paper.html", paper_context(a))
    if retarget:
        resp["HX-Retarget"] = "#paper"
        resp["HX-Reswap"] = "innerHTML"
    if toast:
        toast_header(resp, toast, level)
    return resp


@staff_required
def review(request, pk):
    a = get_assessment(request, pk)
    if a.status in (AssessmentStatus.DRAFT, AssessmentStatus.GENERATING):
        return redirect("assessments:generating", pk=a.pk)
    prof = AssessmentProctoring.objects.filter(assessment=a).first()
    if prof is None:
        prof = AssessmentProctoring.objects.create(assessment=a, **services.proctoring_initial())
    invitations = []
    if a.status in (AssessmentStatus.APPROVED, AssessmentStatus.ARCHIVED):
        for inv in a.invitations.select_related("org_candidate", "sent_by").order_by("-created_at"):
            inv.copy_link = stored_link(inv) if inv.status in (InvitationStatus.PENDING,
                                                               InvitationStatus.IN_PROGRESS) else ""
            invitations.append(inv)
    ctx = paper_context(a)
    ctx.update({
        "prof": prof, "pform": ProctoringForm(instance=prof, prefix="pr"), "invitations": invitations,
        "purpose_label": PURPOSE_LABELS.get(a.purpose, a.purpose),
        "new_link": request.session.pop("pmx_new_link", None),
    })
    return render(request, "assessments/review.html", ctx)


@staff_required
@require_POST
def approve(request, pk):
    a = get_assessment(request, pk)
    try:
        services.approve(a, request.user)
    except AssessmentError as exc:
        messages.error(request, str(exc))
        return redirect("assessments:review", pk=a.pk)
    audit(request, "assessments.approve", a, {"questions": a.items.count()})
    messages.success(request, _("Approved. The paper is frozen and its questions are in your bank."))
    return redirect("assessments:review", pk=a.pk)


@staff_required
@require_POST
def duplicate(request, pk):
    a = get_assessment(request, pk)
    new = services.duplicate(a, request.user)
    audit(request, "assessments.duplicate", new, {"from": str(a.pk)})
    messages.success(request, _("A new copy is ready for review."))
    return redirect("assessments:review", pk=new.pk)


@staff_required
@require_POST
def proctoring_update(request, pk):
    a = get_assessment(request, pk)
    prof = get_object_or_404(AssessmentProctoring, assessment=a)
    if prof.frozen_at:
        messages.error(request, _("The proctoring profile is frozen because the assessment was sent."))
        return redirect("assessments:review", pk=a.pk)
    form = ProctoringForm(request.POST, instance=prof, prefix="pr")
    if form.is_valid():
        form.save()
        audit(request, "assessments.proctoring_update", a, form.cleaned_data)
        messages.success(request, _("Proctoring profile saved."))
    else:
        messages.error(request, _("Please correct the proctoring settings: %(e)s") % {
            "e": "; ".join(str(e) for errs in form.errors.values() for e in errs)})
    return redirect("assessments:review", pk=a.pk)
