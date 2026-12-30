"""Hiring screens: S20 JD list, S21 JD editor + pipeline, S30 candidates, S31 add/bulk, S32 profile."""
from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.permissions import can_see_candidate, staff_required, visible_candidates
from apps.core.storage import TenantStorage

from . import services
from .forms import CandidateEditForm, CandidateForm, JdForm
from .models import (
    Application,
    ApplicationStatus,
    CandidateSkill,
    Importance,
    JdSkill,
    JdStatus,
    JobDescription,
    OrgCandidate,
)
from .services import HiringError

PAGE_SIZE = 25


def _htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _sees_all(user) -> bool:
    from apps.org.models import OrgSettings

    return user.is_org_admin or OrgSettings.get_cached().hr_sees_all_candidates


def _candidates_for(user, qs=None):
    """ORG-04 via visible_candidates, plus candidates the user put into one of their own applications."""
    qs = OrgCandidate.objects.all() if qs is None else qs
    if _sees_all(user):
        return visible_candidates(user, qs)
    return qs.filter(Q(pk__in=visible_candidates(user, OrgCandidate.objects.all()).values("pk")) |
                     Q(applications__owner=user)).distinct()


def _applications_for(user, qs):
    if _sees_all(user):
        return qs
    return qs.filter(Q(org_candidate__owner=user) | Q(owner=user))


def _get_candidate(request, pk) -> OrgCandidate:
    oc = get_object_or_404(OrgCandidate, pk=pk, anonymised_at__isnull=True)
    if not (can_see_candidate(request.user, oc) or oc.applications.filter(owner=request.user).exists()):
        raise Http404
    return oc


def _get_application(request, pk) -> Application:
    app = get_object_or_404(Application.objects.select_related("jd", "org_candidate"), pk=pk)
    if not (can_see_candidate(request.user, app.org_candidate) or app.owner_id == request.user.pk):
        raise Http404
    return app


def _job_for(target, *kinds):
    try:
        return services.active_job(target, kinds)
    except ImportError:
        return None


def _job_url(job) -> str:
    if job is None:
        return ""
    try:
        return reverse("ai:job_status", args=[job.pk])
    except NoReverseMatch:
        return ""


def _assessment_create_url(**params) -> str:
    try:
        base = reverse("assessments:create")
    except NoReverseMatch:
        base = "/assessments/new/"
    from urllib.parse import urlencode

    return f"{base}?{urlencode(params)}"


# ======================================================================= S20 JD list
@staff_required
@require_GET
def jd_list(request):
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    base = JobDescription.objects.all()
    if q:
        base = base.filter(Q(title__icontains=q) | Q(department__icontains=q) | Q(location__icontains=q) |
                           Q(skills__skill_name__icontains=q)).distinct()
    counts = services.jd_counts(JobDescription.objects.filter(pk__in=base.values("pk")))
    qs = base.filter(status=status) if status in JdStatus.values else base
    qs = qs.select_related("owner").annotate(n_candidates=Count("applications", distinct=True))
    page = Paginator(qs.order_by("-created_at"), PAGE_SIZE).get_page(request.GET.get("page"))
    tabs = [("", _("All"), counts.get("all", 0))] + [(v, _(label), counts.get(v, 0)) for v, label in JdStatus.choices]
    ctx = {"page": page, "q": q, "status": status if status in JdStatus.values else "", "tabs": tabs,
           "total": JobDescription.objects.count()}
    if _htmx(request):
        return render(request, "hiring/_jd_results.html", ctx)
    return render(request, "hiring/jd_list.html", ctx)


# ======================================================================= S21 JD editor
@staff_required
def jd_create(request):
    return _jd_form(request, JobDescription())


@staff_required
def jd_edit(request, pk):
    return _jd_form(request, get_object_or_404(JobDescription, pk=pk))


def _jd_form(request, jd):
    creating = jd._state.adding
    old_text = jd.description_text
    form = JdForm(request.POST or None, request.FILES or None, instance=jd)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        text_changed = (obj.description_text or "").strip() != (old_text or "").strip()
        try:
            obj, _job = services.save_jd(obj, user=request.user, request=request, text_changed=text_changed,
                                         upload=form.upload)
        except ImportError:
            messages.error(request, _("The AI service is not available right now. Please try again later."))
            return render(request, "hiring/jd_form.html", {"form": form, "jd": jd, "creating": creating})
        if creating:
            messages.success(request, _("JD created. Skills are being extracted…"))
        elif text_changed:
            messages.success(request, _("JD saved. Skills are being re-extracted…"))
        else:
            messages.success(request, _("JD saved."))
        return redirect("hiring:jd_detail", pk=obj.pk)
    return render(request, "hiring/jd_form.html", {"form": form, "jd": jd, "creating": creating})


@staff_required
@require_GET
def jd_detail(request, pk):
    jd = get_object_or_404(JobDescription.objects.select_related("owner"), pk=pk)
    apps = _applications_for(request.user, jd.applications.select_related("org_candidate", "owner"))
    status = request.GET.get("status", "")
    sort = request.GET.get("sort", "-score")
    status_counts = {r["status"]: r["n"] for r in apps.values("status").annotate(n=Count("id"))}
    if status in ApplicationStatus.values:
        apps = apps.filter(status=status)
    from django.db.models import F

    order = {
        "-score": [F("match_score").desc(nulls_last=True), "-created_at"],
        "score": [F("match_score").asc(nulls_last=True), "-created_at"],
        "name": ["org_candidate__name"], "-name": ["-org_candidate__name"],
        "recent": ["-created_at"], "status": ["status", "-created_at"],
    }.get(sort) or [F("match_score").desc(nulls_last=True)]
    for oc in {a.org_candidate for a in apps}:
        services.sync_parsed(oc)
    apps = list(apps.order_by(*order))
    job = _job_for(jd, "jd_extract")
    status_tabs = [("", _("All"), sum(status_counts.values()))] + [
        (v, _(label), status_counts.get(v, 0)) for v, label in ApplicationStatus.choices]
    ctx = {
        "jd": jd, "apps": apps, "status": status if status in ApplicationStatus.values else "", "sort": sort,
        "status_tabs": status_tabs, "skills": list(jd.skills.all()), "job": job, "job_url": _job_url(job),
        "bulk_job": _job_for(jd, "bulk_upload"),
        "open_errors": services.validate_open(jd) if jd.status == JdStatus.DRAFT else [],
        "decisions": [(v, ApplicationStatus(v).label) for v in services.HR_DECISIONS],
        "importances": Importance.choices,
    }
    if _htmx(request) and request.GET.get("partial") == "pipeline":
        return render(request, "hiring/_pipeline.html", ctx)
    return render(request, "hiring/jd_detail.html", ctx)


@staff_required
@require_POST
def jd_duplicate(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    copy = services.duplicate_jd(jd, user=request.user, request=request)
    messages.success(request, _("JD duplicated as a new draft."))
    return redirect("hiring:jd_edit", pk=copy.pk)


@staff_required
@require_POST
def jd_status(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    new = request.POST.get("status", "")
    try:
        services.set_jd_status(jd, new, request=request)
        messages.success(request, _("JD is now open.") if new == JdStatus.OPEN else _("JD closed."))
    except (HiringError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("hiring:jd_detail", pk=jd.pk)


@staff_required
@require_POST
def jd_reextract(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    services.start_jd_extraction(jd, request.user)
    messages.success(request, _("Skill extraction started."))
    return redirect("hiring:jd_detail", pk=jd.pk)


@staff_required
@require_GET
def jd_source(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    if not jd.source_file_path:
        raise Http404
    return redirect(TenantStorage().signed_url(jd.source_file_path))


def _render_jd_skills(request, jd, error=""):
    return render(request, "hiring/_jd_skills.html", {"jd": jd, "skills": list(jd.skills.all()),
                                                      "skill_error": error, "importances": Importance.choices})


@staff_required
@require_POST
def jd_skill_add(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    error = ""
    try:
        services.add_jd_skill(jd, request.POST.get("name", ""), request.POST.get("importance", Importance.CORE),
                              request=request)
    except HiringError as exc:
        error = str(exc)
    if _htmx(request):
        return _render_jd_skills(request, jd, error)
    if error:
        messages.error(request, error)
    return redirect("hiring:jd_detail", pk=jd.pk)


@staff_required
@require_POST
def jd_skill_update(request, pk, skill_id):
    skill = get_object_or_404(JdSkill.objects.select_related("jd"), pk=skill_id, jd_id=pk)
    error = ""
    kwargs = {"importance": request.POST.get("importance") or None, "weight": request.POST.get("weight")}
    if "expected_years" in request.POST:
        kwargs["expected_years"] = request.POST.get("expected_years")
    try:
        services.update_jd_skill(skill, request=request, **kwargs)
    except HiringError as exc:
        error = str(exc)
    if _htmx(request):
        return _render_jd_skills(request, skill.jd, error)
    if error:
        messages.error(request, error)
    return redirect("hiring:jd_detail", pk=pk)


@staff_required
@require_POST
def jd_skill_delete(request, pk, skill_id):
    skill = get_object_or_404(JdSkill.objects.select_related("jd"), pk=skill_id, jd_id=pk)
    jd = skill.jd
    services.remove_jd_skill(skill, request=request)
    if _htmx(request):
        return _render_jd_skills(request, jd)
    return redirect("hiring:jd_detail", pk=pk)


@staff_required
@require_GET
def skill_suggest(request):
    q = request.GET.get("name", "") or request.GET.get("q", "")
    items: list[str] = []
    if len(q.strip()) >= 1:
        try:
            from apps.ai.skills import skill_suggestions

            items = skill_suggestions(q.strip()[:60], limit=10)
        except ImportError:
            items = []
    return render(request, "hiring/_skill_suggest.html", {"items": items})


# ======================================================================= pipeline actions (CAN-07)
@staff_required
@require_POST
def application_status(request, pk):
    app = _get_application(request, pk)
    try:
        services.change_status(app, request.POST.get("status", ""), note=request.POST.get("note", ""),
                               request=request)
        messages.success(request, _("%(name)s is now %(status)s.") % {
            "name": app.org_candidate.name, "status": app.get_status_display()})
    except HiringError as exc:
        messages.error(request, str(exc))
    nxt = request.POST.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect("hiring:jd_detail", pk=app.jd_id)


@staff_required
@require_POST
def application_bulk(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    ids = request.POST.getlist("app")
    action = request.POST.get("action", "")
    if action not in services.HR_DECISIONS:
        messages.error(request, _("Choose shortlist or reject."))
        return redirect("hiring:jd_detail", pk=jd.pk)
    apps = _applications_for(request.user, jd.applications.filter(pk__in=ids).select_related("org_candidate", "jd"))
    if not ids or not apps:
        messages.error(request, _("Select at least one candidate."))
        return redirect("hiring:jd_detail", pk=jd.pk)
    done, errors = services.bulk_change_status(list(apps), action, note=request.POST.get("note", ""),
                                               request=request)
    if done:
        messages.success(request, _("%(n)d candidates updated.") % {"n": done})
    for e in errors[:5]:
        messages.warning(request, e)
    return redirect(f"{reverse('hiring:jd_detail', args=[jd.pk])}?{request.POST.get('qs', '')}")


# ======================================================================= S30 candidate list
@staff_required
@require_GET
def candidate_list(request):
    q = request.GET.get("q", "").strip()
    qs = _candidates_for(request.user, OrgCandidate.objects.filter(anonymised_at__isnull=True))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(skills__skill_name__icontains=q) |
                       Q(current_title__icontains=q)).distinct()
    qs = (OrgCandidate.objects.filter(pk__in=qs.values("pk")).select_related("owner")
          .annotate(n_apps=Count("applications", distinct=True)).prefetch_related("skills").order_by("-created_at"))
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get("page"))
    _attach_latest_invitations(page.object_list)
    ctx = {"page": page, "q": q}
    if _htmx(request):
        return render(request, "hiring/_candidate_results.html", ctx)
    return render(request, "hiring/candidate_list.html", ctx)


def _attach_latest_invitations(candidates) -> None:
    """c.latest_inv = newest non-superseded invitation (with attempt/result) for each candidate on the page."""
    from apps.assessments.models import Invitation

    cands = list(candidates)
    latest: dict = {}
    for inv in (Invitation.objects.filter(org_candidate__in=cands).exclude(status="superseded")
                .select_related("assessment", "attempt", "attempt__result").order_by("org_candidate_id", "-created_at")):
        if inv.org_candidate_id not in latest:
            _decorate_invitation(inv)
            latest[inv.org_candidate_id] = inv
    for c in cands:
        c.latest_inv = latest.get(c.pk)


# ======================================================================= S31 add candidate + bulk
@staff_required
def candidate_add(request, pk=None):
    jd = get_object_or_404(JobDescription, pk=pk) if pk else None
    if jd is None and request.GET.get("jd"):
        try:
            jd = JobDescription.objects.filter(pk=request.GET["jd"]).first()
        except ValidationError:
            jd = None
    form = CandidateForm(request.POST or None, request.FILES or None, fixed_jd=jd)
    if jd is not None and jd.status == JdStatus.CLOSED:
        messages.error(request, _("This JD is closed and accepts no new candidates."))
        return redirect("hiring:jd_detail", pk=jd.pk)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        target = jd or cd.get("jd")
        try:
            result = services.add_candidate(name=cd["name"], email=cd["email"], phone=cd.get("phone", ""),
                                            experience=cd.get("experience"), resume=form.resume_payload,
                                            jd=target, user=request.user, request=request)
        except HiringError as exc:
            form.add_error(None, str(exc))
        else:
            if result.reused:
                messages.warning(request, _("A candidate with this email already existed; the record was reused."))
            else:
                messages.success(request, _("Candidate added."))
            if result.job is not None:
                messages.info(request, _("Resume is being parsed…"))
            if jd is not None:
                return redirect("hiring:jd_detail", pk=jd.pk)
            return redirect("hiring:candidate_detail", pk=result.org_candidate.pk)
    return render(request, "hiring/candidate_form.html", {"form": form, "jd": jd})


@staff_required
@require_GET
def check_email(request):
    email = request.GET.get("email", "").strip()
    existing = services.find_existing(email) if "@" in email else None
    visible = existing is not None and (can_see_candidate(request.user, existing))
    return render(request, "hiring/_email_check.html", {"existing": existing, "visible": visible})


@staff_required
def bulk_upload(request, pk):
    jd = get_object_or_404(JobDescription, pk=pk)
    error = ""
    if jd.status == JdStatus.CLOSED:
        messages.error(request, _("This JD is closed and accepts no new candidates."))
        return redirect("hiring:jd_detail", pk=jd.pk)
    if request.method == "POST":
        uploads = request.FILES.getlist("files")
        if len(uploads) > services.MAX_BULK_FILES:
            error = _("You can upload at most %(n)d files at a time.") % {"n": services.MAX_BULK_FILES}
        else:
            too_big = [f.name for f in uploads if f.size > services.MAX_ZIP_BYTES]
            if too_big:
                error = _("The file is too large: %(name)s") % {"name": too_big[0]}
            else:
                try:
                    job = services.start_bulk_upload(jd, [(f.name, f.read()) for f in uploads],
                                                     user=request.user, request=request)
                    return redirect("hiring:bulk_status", pk=jd.pk, job_id=job.pk)
                except ValidationError as exc:
                    error = exc.messages[0]
                except HiringError as exc:
                    error = str(exc)
    return render(request, "hiring/bulk_upload.html", {"jd": jd, "error": error,
                                                       "max_files": services.MAX_BULK_FILES})


@staff_required
@require_GET
def bulk_status(request, pk, job_id):
    from apps.ai.models import AiJob

    jd = get_object_or_404(JobDescription, pk=pk)
    job = get_object_or_404(AiJob, pk=job_id, kind="bulk_upload", target_id=jd.pk)
    files = (job.result or {}).get("files") or []
    pending = [f for f in (job.params or {}).get("files", [])[len(files):]]
    ctx = {"jd": jd, "job": job, "files": files, "pending": pending,
           "running": job.status in ("queued", "running"),
           "total": len((job.params or {}).get("files", []))}
    if _htmx(request):
        return render(request, "hiring/_bulk_progress.html", ctx)
    return render(request, "hiring/bulk_status.html", ctx)


# ======================================================================= S32 candidate profile
def _decorate_invitation(inv) -> None:
    """Attach attempt/result display fields used by the candidate profile (latest status + results table)."""
    from django.core.exceptions import ObjectDoesNotExist
    from django.urls import NoReverseMatch, reverse

    try:
        attempt = inv.attempt
    except ObjectDoesNotExist:  # not started yet
        attempt = None
    try:
        result = attempt.result if attempt is not None else None
    except ObjectDoesNotExist:
        result = None
    inv.attempt_obj, inv.result_obj, inv.result_url = attempt, result, ""
    if result is not None:
        try:
            inv.result_url = reverse("results:detail", kwargs={"attempt_id": attempt.pk})
        except NoReverseMatch:
            pass
    inv.assessment_url = f"/assessments/{inv.assessment_id}/"
    if attempt is not None:
        inv.when = attempt.submitted_at or attempt.started_at
    else:
        inv.when = inv.sent_at or inv.created_at


@staff_required
@require_GET
def candidate_detail(request, pk):
    oc = _get_candidate(request, pk)
    services.sync_parsed(oc)
    apps = list(_applications_for(request.user, oc.applications.select_related("jd", "owner")))
    for a in apps:
        a.parts = services.match_parts(a)
        a.bd = a.match_breakdown or {}
    from apps.assessments.models import Assessment, Invitation
    from apps.audit.models import AuditLog

    invitations = list(Invitation.objects.filter(org_candidate=oc)
                       .select_related("assessment", "attempt", "attempt__result").order_by("-created_at")[:20])
    for inv in invitations:
        _decorate_invitation(inv)
    # assessments prepared for this person that were never sent (draft / review / approved)
    assessments = (Assessment.objects.filter(Q(org_candidate=oc) | Q(application__org_candidate=oc))
                   .exclude(pk__in=[i.assessment_id for i in invitations]).distinct().order_by("-created_at")[:20])
    ids = [str(oc.pk)] + [str(a.pk) for a in apps]
    job = _job_for(oc, "resume_parse")
    audit_rows = AuditLog.objects.filter(entity_id__in=ids).order_by("-created_at")[:12]
    open_jds = (JobDescription.objects.exclude(status=JdStatus.CLOSED)
                .exclude(pk__in=oc.applications.values("jd_id")).order_by("title"))
    ctx = {
        "oc": oc, "apps": apps, "skills": list(oc.skills.all()), "parsed": services.parsed_display(oc),
        "assessments": assessments, "invitations": invitations, "audit_rows": audit_rows,
        "latest_inv": next((i for i in invitations if i.status != "superseded"), None),
        "job": job, "job_url": _job_url(job), "open_jds": open_jds,
        "create_url": _assessment_create_url(candidate=oc.pk),
        "edit_form": CandidateEditForm(initial={
            "name": oc.name, "phone": oc.phone, "location": oc.location, "current_title": oc.current_title,
            "total_experience_years": oc.total_experience_years}),
    }
    for a in apps:
        a.create_url = _assessment_create_url(application=a.pk)
    return render(request, "hiring/candidate_detail.html", ctx)


@staff_required
@require_POST
def candidate_edit(request, pk):
    oc = _get_candidate(request, pk)
    form = CandidateEditForm(request.POST)
    if form.is_valid():
        services.update_candidate(oc, form.cleaned_data, request=request)
        messages.success(request, _("Candidate updated."))
    else:
        for errs in form.errors.values():
            messages.error(request, errs[0])
    return redirect("hiring:candidate_detail", pk=oc.pk)


@staff_required
@require_POST
def candidate_notes(request, pk):
    oc = _get_candidate(request, pk)
    services.update_candidate(oc, {"notes": request.POST.get("notes", "")[:5000]}, request=request)
    if _htmx(request):
        return HttpResponse(f'<span class="xs subtle">{_("Saved")}</span>')
    messages.success(request, _("Notes saved."))
    return redirect("hiring:candidate_detail", pk=oc.pk)


@staff_required
@require_GET
def resume_download(request, pk):
    oc = _get_candidate(request, pk)
    if not oc.resume_path:
        raise Http404
    services._audit(request, "candidate.resume_download", oc)
    return redirect(TenantStorage().signed_url(oc.resume_path))


@staff_required
@require_POST
def resume_upload(request, pk):
    oc = _get_candidate(request, pk)
    f = request.FILES.get("resume")
    try:
        if not f:
            raise ValidationError(_("Choose a file."))
        services.validate_upload(f.name, f.size, services.RESUME_EXTS)
        data = f.read()
        text = services.extract(f.name, data)
        if services.store_resume(oc, f.name, data, text):
            services._audit(request, "candidate.resume_upload", oc, {"file": oc.resume_filename})
            services.start_parse(oc, request.user)
            messages.success(request, _("Resume uploaded. Parsing…"))
        else:
            messages.info(request, _("This resume is already on file."))
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect("hiring:candidate_detail", pk=oc.pk)


@staff_required
@require_POST
def candidate_apply(request, pk):
    oc = _get_candidate(request, pk)
    jd = get_object_or_404(JobDescription, pk=request.POST.get("jd") or None)
    try:
        services.add_to_jd(oc, jd, user=request.user, request=request)
        messages.success(request, _("Added to %(jd)s.") % {"jd": jd.title})
    except HiringError as exc:
        messages.error(request, str(exc))
    return redirect("hiring:candidate_detail", pk=oc.pk)


def _render_cand_skills(request, oc, error=""):
    apps = list(_applications_for(request.user, oc.applications.select_related("jd")))
    for a in apps:
        a.parts, a.bd = services.match_parts(a), a.match_breakdown or {}
        a.create_url = _assessment_create_url(application=a.pk)
    return render(request, "hiring/_cand_skills.html", {"oc": oc, "skills": list(oc.skills.all()),
                                                        "skill_error": error, "apps": apps, "oob_scores": True})


@staff_required
@require_POST
def cand_skill_add(request, pk):
    oc = _get_candidate(request, pk)
    error = ""
    try:
        services.set_candidate_skill(oc, request.POST.get("name", ""), request.POST.get("years"), request=request)
    except HiringError as exc:
        error = str(exc)
    if _htmx(request):
        return _render_cand_skills(request, oc, error)
    if error:
        messages.error(request, error)
    return redirect("hiring:candidate_detail", pk=oc.pk)


@staff_required
@require_POST
def cand_skill_update(request, skill_id):
    skill = get_object_or_404(CandidateSkill.objects.select_related("org_candidate"), pk=skill_id)
    oc = _get_candidate(request, skill.org_candidate_id)
    error = ""
    try:
        services.update_candidate_skill_years(skill, request.POST.get("years"), request=request)
    except HiringError as exc:
        error = str(exc)
    if _htmx(request):
        return _render_cand_skills(request, oc, error)
    return redirect("hiring:candidate_detail", pk=oc.pk)


@staff_required
@require_POST
def cand_skill_delete(request, skill_id):
    skill = get_object_or_404(CandidateSkill.objects.select_related("org_candidate"), pk=skill_id)
    oc = _get_candidate(request, skill.org_candidate_id)
    services.remove_candidate_skill(skill, request=request)
    if _htmx(request):
        return _render_cand_skills(request, oc)
    return redirect("hiring:candidate_detail", pk=oc.pk)
