"""S43 send and the invitations panel actions (INV-01..03)."""
from __future__ import annotations

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from apps.accounts.permissions import can_see_candidate, staff_required, visible_candidates
from apps.audit.services import audit

from . import invitations
from .forms import VALIDITY_CHOICES, ReissueForm, SendForm
from .models import AssessmentStatus, Invitation, InvitationStatus, Purpose
from .services import AssessmentError, can_see_assessment
from .views import get_assessment

MAX_RECIPIENTS = 50


def _recipients(request, a):
    """Who may receive this paper: the linked person (JD/skill-based) or any visible candidate (template)."""
    from apps.hiring.models import OrgCandidate

    if a.purpose == Purpose.JD_BASED and a.application_id:
        return [a.application.org_candidate], True
    if a.purpose == Purpose.SKILL_BASED and a.org_candidate_id:
        return [a.org_candidate], True
    qs = visible_candidates(request.user, OrgCandidate.objects.filter(anonymised_at__isnull=True)).order_by("name")
    return qs, False


@staff_required
def send(request, pk):
    from apps.org.models import OrgSettings

    a = get_assessment(request, pk)
    if a.status != AssessmentStatus.APPROVED:
        messages.error(request, _("Approve the paper before sending it."))
        return redirect("assessments:review", pk=a.pk)
    org = OrgSettings.get_cached()
    recipients, fixed = _recipients(request, a)
    q = request.GET.get("q", "").strip()
    if not fixed and q:
        from django.db.models import Q

        recipients = recipients.filter(Q(name__icontains=q) | Q(email__icontains=q))
    open_ids = set(a.invitations.filter(status__in=[InvitationStatus.PENDING, InvitationStatus.IN_PROGRESS])
                   .values_list("org_candidate_id", flat=True))
    sent, errors = [], []
    if request.method == "POST":
        form = SendForm(request.POST)
        ids = request.POST.getlist("candidates")
        if fixed:
            ids = [str(recipients[0].pk)] if ids else []
        if not ids:
            errors.append(_("Choose at least one candidate."))
        if len(ids) > MAX_RECIPIENTS:
            errors.append(_("Send to at most %(n)d candidates at a time.") % {"n": MAX_RECIPIENTS})
        if form.is_valid() and not errors:
            from apps.hiring.models import OrgCandidate

            for oc in OrgCandidate.objects.filter(pk__in=ids, anonymised_at__isnull=True):
                if not can_see_candidate(request.user, oc):
                    continue
                if oc.pk in open_ids:
                    errors.append(_("%(name)s already has an open link for this assessment. Re-issue it instead.")
                                  % {"name": oc.name})
                    continue
                application = a.application if (a.application_id and a.application.org_candidate_id == oc.pk) else None
                try:
                    inv, link = invitations.send_invitation(
                        a, oc, sent_by=request.user, validity_hours=form.cleaned_data["validity_hours"],
                        message=form.cleaned_data["message"], application=application)
                except AssessmentError as exc:
                    errors.append(f"{oc.name}: {exc}")
                    continue
                audit(request, "assessments.invite", inv, {"assessment": str(a.pk), "candidate": str(oc.pk),
                                                           "validity_hours": form.cleaned_data["validity_hours"],
                                                           "email_sent": inv.email_sent})
                sent.append({"oc": oc, "inv": inv, "link": link})
            if sent and not errors:
                messages.success(request, _("Sent to %(n)d candidate(s).") % {"n": len(sent)})
    else:
        form = SendForm(initial={"validity_hours": org.default_link_validity_hours})
    choices = list(VALIDITY_CHOICES)
    if org.default_link_validity_hours not in [c[0] for c in choices]:
        choices.append((org.default_link_validity_hours, _("%(h)d hours") % {"h": org.default_link_validity_hours}))
        choices.sort()
    return render(request, "assessments/send.html", {
        "a": a, "form": form, "recipients": recipients if fixed else recipients[:300], "fixed": fixed, "q": q,
        "open_ids": open_ids, "sent": sent, "errors": errors, "validity_choices": choices, "org": org,
        "selected": set(request.POST.getlist("candidates")) if request.method == "POST" else set(),
    })


@staff_required
def reissue(request, inv_pk):
    inv = get_object_or_404(Invitation.objects.select_related("assessment", "org_candidate"), pk=inv_pk)
    if not can_see_assessment(request.user, inv.assessment) or not can_see_candidate(request.user, inv.org_candidate):
        from django.http import Http404

        raise Http404
    if request.method != "POST":
        attempt = invitations._attempt(inv)
        return render(request, "assessments/reissue.html", {"inv": inv, "a": inv.assessment, "form": ReissueForm(),
                                                            "attempt": attempt})
    form = ReissueForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("A reason is required to re-issue a link."))
        return redirect("assessments:review", pk=inv.assessment_id)
    try:
        new, link = invitations.reissue(inv, reason=form.cleaned_data["reason"], by=request.user)
    except AssessmentError as exc:
        messages.error(request, str(exc))
        return redirect("assessments:review", pk=inv.assessment_id)
    audit(request, "assessments.reissue", new, {"old": str(inv.pk), "reason": form.cleaned_data["reason"]})
    request.session["pmx_new_link"] = {"name": inv.org_candidate.name, "link": link}
    messages.success(request, _("A new link was sent to %(name)s; the old one no longer works.")
                     % {"name": inv.org_candidate.name})
    return redirect("assessments:review", pk=inv.assessment_id)
