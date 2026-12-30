"""S42 inline paper editing (HTMX) and S44 coding question review."""
from __future__ import annotations

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from apps.accounts.permissions import staff_required
from apps.audit.services import audit

from . import services
from .models import (
    AssessmentQuestion,
    CodingLanguage,
    Question,
    QuestionStatus,
    QuestionType,
    VerificationStatus,
)
from .services import AssessmentError
from .views import get_assessment, job_status_url, render_paper


def _item(request, pk, item_pk) -> AssessmentQuestion:
    a = get_assessment(request, pk)
    item = get_object_or_404(AssessmentQuestion.objects.select_related("question", "assessment"),
                             pk=item_pk, assessment=a)
    item.assessment = a
    return item


def _frozen_response(request, a):
    return render_paper(request, a, toast=_("This paper is frozen and can no longer be changed."), level="error",
                        retarget=True)


@staff_required
@require_http_methods(["GET", "POST"])
def item_edit(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen:
        return _frozen_response(request, a)
    if item.question.type == QuestionType.CODING:
        resp = HttpResponse("")
        resp["HX-Redirect"] = reverse("assessments:coding", args=[a.pk, item.pk])
        return resp
    error = ""
    if request.method == "POST":
        texts = request.POST.getlist("option_text")
        correct = set(request.POST.getlist("option_correct"))
        options = [{"text": t, "is_correct": str(i) in correct} for i, t in enumerate(texts)]
        qtype = request.POST.get("type", item.question.type)
        try:
            services.update_mcq(item, text=request.POST.get("text", ""),
                                explanation=request.POST.get("explanation", ""),
                                points=request.POST.get("points", "1"),
                                difficulty=request.POST.get("difficulty", "medium"), qtype=qtype,
                                options=options, user=request.user)
        except AssessmentError as exc:
            error = str(exc)
            draft = {"text": request.POST.get("text", ""), "explanation": request.POST.get("explanation", ""),
                     "points": request.POST.get("points", ""), "difficulty": request.POST.get("difficulty", ""),
                     "type": qtype, "options": options}
            return render(request, "assessments/_item_edit.html", {"a": a, "item": item, "draft": draft,
                                                                   "error": error})
        audit(request, "assessments.item_edit", item, {"assessment": str(a.pk)})
        return render_paper(request, a, toast=_("Question saved."), retarget=True)
    q = item.question
    draft = {"text": q.text, "explanation": q.explanation, "points": item.points, "difficulty": q.difficulty,
             "type": q.type, "options": [{"text": o.text, "is_correct": o.is_correct} for o in q.options.all()]}
    return render(request, "assessments/_item_edit.html", {"a": a, "item": item, "draft": draft})


@staff_required
def item_card(request, pk, item_pk):
    """Cancel an inline edit: render the read-only card again."""
    item = _item(request, pk, item_pk)
    return render(request, "assessments/_item.html", {"a": item.assessment, "item": item,
                                                      "frozen": item.assessment.is_frozen})


@staff_required
@require_POST
def item_regenerate(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen:
        return _frozen_response(request, a)
    try:
        new = services.regenerate(item)
    except AssessmentError as exc:
        return render_paper(request, a, toast=str(exc), level="error")
    except Exception:  # noqa: BLE001 - AiError or AI module unavailable
        return render_paper(request, a, toast=_("The AI could not regenerate this question. Try again or "
                                                "replace it from the bank."), level="error")
    audit(request, "assessments.item_regenerate", new, {"assessment": str(a.pk)})
    return render_paper(request, a, toast=_("A fresh question was drafted."))


@staff_required
@require_POST
def item_delete(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen:
        return _frozen_response(request, a)
    audit(request, "assessments.item_delete", item, {"assessment": str(a.pk), "question": str(item.question_id)})
    services.delete_item(item)
    return render_paper(request, a, toast=_("Question removed."))


@staff_required
@require_POST
def item_move(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen:
        return _frozen_response(request, a)
    services.move_item(item, "up" if request.POST.get("direction") == "up" else "down")
    audit(request, "assessments.item_move", item, {"direction": request.POST.get("direction", "")})
    return render_paper(request, a)


# ---------------------------------------------------------------- bank modal (add / replace)

@staff_required
def bank_search(request, pk):
    a = get_assessment(request, pk)
    mode = "replace" if request.GET.get("mode") == "replace" else "add"
    item = None
    if mode == "replace":
        item = get_object_or_404(AssessmentQuestion.objects.select_related("question"),
                                 pk=request.GET.get("item"), assessment=a)
    skill = request.GET.get("skill", item.question.skill_name if item else "")
    difficulty = request.GET.get("difficulty", item.question.difficulty if item else "")
    qtype = request.GET.get("type", "")
    qs = services.bank_queryset(skill=skill, difficulty=difficulty, qtype=qtype, q=request.GET.get("q", "").strip())
    qs = qs.exclude(id__in=a.items.values("question_id")).prefetch_related("options")
    if item and item.question.type == QuestionType.CODING and not qtype:
        qs = qs.filter(type=QuestionType.CODING)
    results = services.preferred_bank_order(qs[:200])[:30]
    skills = sorted({s["name"] for s in a.skills or []} | set(
        Question.objects.filter(status=QuestionStatus.APPROVED).values_list("skill_name", flat=True).distinct()[:200]),
        key=str.lower)
    return render(request, "assessments/_bank_modal.html", {
        "a": a, "mode": mode, "item": item, "results": results, "skill": skill, "difficulty": difficulty,
        "type": qtype, "q": request.GET.get("q", ""), "skills": skills, "types": QuestionType.choices})


@staff_required
@require_POST
def bank_add(request, pk):
    a = get_assessment(request, pk)
    if a.is_frozen:
        return _frozen_response(request, a)
    q = get_object_or_404(Question, pk=request.POST.get("question"))
    try:
        item = services.add_from_bank(a, q)
    except AssessmentError as exc:
        return render_paper(request, a, toast=str(exc), level="error", retarget=True)
    audit(request, "assessments.item_add", item, {"assessment": str(a.pk), "question": str(q.pk)})
    return render_paper(request, a, toast=_("Question added from the bank."), retarget=True)


@staff_required
@require_POST
def bank_replace(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen:
        return _frozen_response(request, a)
    q = get_object_or_404(Question, pk=request.POST.get("question"))
    try:
        services.replace_from_bank(item, q)
    except AssessmentError as exc:
        return render_paper(request, a, toast=str(exc), level="error", retarget=True)
    audit(request, "assessments.item_replace", item, {"assessment": str(a.pk), "question": str(q.pk)})
    return render_paper(request, a, toast=_("Question replaced from the bank."), retarget=True)


# ---------------------------------------------------------------- coding review (S44)

def _coding_post_data(request) -> dict:
    p = request.POST
    cases = []
    for i, vis in enumerate(p.getlist("case_visibility")):
        def at(name, _i=i):
            vals = p.getlist(name)
            return vals[_i] if _i < len(vals) else ""
        cases.append({"visibility": vis, "input": at("case_input"), "expected_output": at("case_output"),
                      "weight": at("case_weight"), "explanation": at("case_explanation"),
                      "delete": at("case_delete") == "1"})
    return {
        "title": p.get("title", ""), "text": p.get("text", ""), "input_format": p.get("input_format", ""),
        "output_format": p.get("output_format", ""), "constraints": p.get("constraints", ""),
        "time_limit_ms": p.get("time_limit_ms"), "memory_mb": p.get("memory_mb"), "points": p.get("points"),
        "allowed_languages": p.getlist("allowed_languages"), "reference_language": p.get("reference_language"),
        "reference_solution": p.get("reference_solution", ""),
        "starters": {lang: p.get(f"starter_{lang}", "") for lang in CodingLanguage.values
                     if f"starter_{lang}" in p},
        "cases": cases,
    }


@staff_required
@require_http_methods(["GET", "POST"])
def coding_review(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if item.question.type != QuestionType.CODING:
        return redirect("assessments:review", pk=a.pk)
    error, posted = "", None
    if request.method == "POST":
        if a.is_frozen:
            messages.error(request, _("This paper is frozen and can no longer be changed."))
            return redirect("assessments:coding", pk=a.pk, item_pk=item.pk)
        posted = _coding_post_data(request)
        try:
            changed = services.update_coding(item, posted, request.user)
        except AssessmentError as exc:
            error = str(exc)
        else:
            audit(request, "assessments.coding_edit", item.question, {"assessment": str(a.pk),
                                                                      "reverify": changed})
            if changed and request.POST.get("then") == "verify":
                return _verify(request, a, item)
            messages.success(request, _("Saved. Tests, limits or the reference changed, so verify again before "
                                        "approving.") if changed else _("Saved."))
            return redirect("assessments:coding", pk=a.pk, item_pk=item.pk)
    item.refresh_from_db()
    q = item.question
    data = services.coding_view_data(q)
    job = None
    try:
        job = services.latest_job(q, "coding_verify")
    except Exception:  # noqa: BLE001
        job = None
    running = job is not None and job.status in ("queued", "running")
    langs = []
    for value, label in CodingLanguage.choices:
        code = data["starters"].get(value, "")
        if posted is not None:
            code = posted["starters"].get(value, code)
        allowed = (value in posted["allowed_languages"]) if posted is not None else (
            value in (data["problem"].allowed_languages or []))
        langs.append({"value": value, "label": label, "code": code, "allowed": allowed})
    cases = data["cases"]
    cp = data["problem"]
    vals = {"title": q.title, "text": q.text, "input_format": cp.input_format, "output_format": cp.output_format,
            "constraints": cp.constraints, "time_limit_ms": cp.time_limit_ms, "memory_mb": cp.memory_mb,
            "points": item.points, "reference_language": cp.reference_language}
    if posted is not None:
        cases = [c for c in posted["cases"] if not c["delete"]]
        vals.update({k: posted.get(k) for k in vals})
    return render(request, "assessments/coding.html", {
        "a": a, "item": item, "q": q, "cp": data["problem"], "reference": posted["reference_solution"]
        if posted is not None else data["reference"], "langs": langs, "cases": cases, "posted": posted,
        "vals": vals, "error": error, "frozen": a.is_frozen, "job": job, "running": running,
        "job_url": job_status_url(job),
        "VerificationStatus": VerificationStatus, "languages": CodingLanguage.choices,
    })


def _verify(request, a, item):
    try:
        services.start_verification(item.question, request.user,
                                     redirect=reverse("assessments:coding", args=[a.pk, item.pk]))
    except Exception:  # noqa: BLE001
        messages.error(request, _("Verification could not be started. Please try again."))
    else:
        audit(request, "assessments.coding_verify", item.question, {"assessment": str(a.pk)})
        messages.success(request, _("Verification started: the reference solution is running on every test case."))
    return redirect("assessments:coding", pk=a.pk, item_pk=item.pk)


@staff_required
@require_POST
def coding_verify(request, pk, item_pk):
    item = _item(request, pk, item_pk)
    a = item.assessment
    if a.is_frozen or item.question.type != QuestionType.CODING:
        return redirect("assessments:review", pk=a.pk)
    return _verify(request, a, item)


@staff_required
def coding_status(request, pk, item_pk):
    """Polled while a verification job runs; refreshes the page when it is done."""
    item = _item(request, pk, item_pk)
    job = None
    try:
        job = services.latest_job(item.question, "coding_verify")
    except Exception:  # noqa: BLE001
        job = None
    if job is None or job.status in ("done", "failed"):
        resp = HttpResponse("")
        resp["HX-Refresh"] = "true"
        return resp
    resp = render(request, "assessments/_verify_progress.html", {"a": item.assessment, "item": item, "job": job})
    return resp

