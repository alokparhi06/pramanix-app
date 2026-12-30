"""S14 question bank: approved questions, p-value stats, retire / restore (AIG-07)."""
from __future__ import annotations

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Case, Count, ExpressionWrapper, F, FloatField, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.permissions import org_admin_required, staff_required
from apps.audit.services import audit

from . import services
from .models import AssessmentQuestion, Question, QuestionStatus, QuestionType
from .services import AssessmentError


@staff_required
def bank(request):
    f = {k: request.GET.get(k, "").strip() for k in ("skill", "type", "difficulty", "status", "q")}
    status = f["status"] or QuestionStatus.APPROVED
    qs = services.bank_queryset(skill=f["skill"], qtype=f["type"], difficulty=f["difficulty"], status=status,
                                q=f["q"])
    sort = request.GET.get("sort", "")
    qs = qs.annotate(pv=Case(When(times_served=0, then=Value(None)),
                             default=ExpressionWrapper(F("times_correct") * 1.0 / F("times_served"),
                                                       output_field=FloatField()),
                             output_field=FloatField()))
    order = {"pvalue": F("pv").asc(nulls_last=True), "served": F("times_served").desc(),
             "skill": F("skill_name").asc()}.get(sort, F("approved_at").desc(nulls_last=True))
    page = Paginator(qs.order_by(order, "-created_at"), 25).get_page(request.GET.get("page"))
    bank_all = Question.objects.exclude(status=QuestionStatus.DRAFT)
    stats = bank_all.aggregate(
        approved=Count("id", filter=Q(status=QuestionStatus.APPROVED)),
        retired=Count("id", filter=Q(status=QuestionStatus.RETIRED)),
        coding=Count("id", filter=Q(status=QuestionStatus.APPROVED, type=QuestionType.CODING)),
    )
    skills = list(bank_all.order_by("skill_name").values_list("skill_name", flat=True).distinct())
    return render(request, "assessments/bank.html", {
        "page": page, "f": f, "status": status, "sort": sort, "stats": stats, "skills": skills,
        "types": QuestionType.choices,
    })


@staff_required
def bank_preview(request, q_pk):
    q = get_object_or_404(Question.objects.exclude(status=QuestionStatus.DRAFT).prefetch_related("options"), pk=q_pk)
    data = None
    if q.type == QuestionType.CODING and hasattr(q, "coding"):
        data = services.coding_view_data(q)
        data["visible"] = [c for c in data["cases"] if c.visibility == "visible"]
        data["hidden_count"] = sum(1 for c in data["cases"] if c.visibility == "hidden")
    used = AssessmentQuestion.objects.filter(question=q).select_related("assessment").order_by("-created_at")[:10]
    return render(request, "assessments/_bank_drawer.html", {"q": q, "coding": data, "used": used})


@org_admin_required
@require_POST
def bank_status(request, q_pk):
    q = get_object_or_404(Question, pk=q_pk)
    action = request.POST.get("action")
    target = QuestionStatus.RETIRED if action == "retire" else QuestionStatus.APPROVED
    try:
        services.set_question_status(q, target)
    except AssessmentError as exc:
        messages.error(request, str(exc))
    else:
        audit(request, "bank.retire" if target == QuestionStatus.RETIRED else "bank.restore", q,
              {"skill": q.skill_name, "type": q.type})
        messages.success(request, _("Question retired; it will not be used in new papers.")
                         if target == QuestionStatus.RETIRED else _("Question restored to the bank."))
    nxt = request.POST.get("next", "")
    if nxt.startswith("/bank"):
        return redirect(nxt)
    return redirect("assessments:bank")
