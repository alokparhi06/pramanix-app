"""Candidate runner screens S51 landing, S56 consent & system check, S52/S57 test, S53 submitted, plus JSON API.

Base URL t/<slug>/<token>/ on the candidate host (public schema) and on tenant hosts (dedicated installs).
The client is resolved from the slug in public, then everything runs inside tenant_context(client).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import wraps

from django.contrib import messages
from django.db import connection, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django_tenants.utils import tenant_context

from apps.candidates_global.decorators import login_url
from apps.core import ratelimit

from .models import Attempt, Consent
from .services import proctoring as P
from .services import runner as R

log = logging.getLogger(__name__)
JSON_MAX_BYTES = 256 * 1024


@dataclass
class Ctx:
    client: object
    invitation: object
    token: str
    slug: str

    def url(self, name: str, **kw) -> str:
        return reverse(f"runner:{name}", kwargs={"slug": self.slug, "token": self.token, **kw})


def _resolve_client(slug: str):
    from apps.tenancy.models import Client

    tenant = getattr(connection, "tenant", None)
    if tenant is not None and tenant.schema_name != "public":
        if getattr(tenant, "slug", None) != slug:
            raise Http404
        return tenant
    client = Client.objects.exclude(schema_name="public").filter(slug=slug).first()
    if client is None:
        raise Http404
    return client


def _find(token: str):
    from apps.assessments.invitations import find_by_token

    return find_by_token(token)


def runner_page(view):
    @wraps(view)
    def wrapper(request, slug, token, *args, **kwargs):
        client = _resolve_client(slug)
        if client.status != "active":
            return render(request, "errors/tenant_unavailable.html", {"tenant": client}, status=503)
        with tenant_context(client):
            inv = _find(token)
            if inv is None:
                return render(request, "runner/invalid.html", status=404)
            cand = getattr(request, "candidate", None)
            if cand is None:
                return redirect(login_url(request.get_full_path(), inv.org_candidate.email))
            if cand.pk != inv.candidate_id:
                return render(request, "runner/wrong_account.html", {"expected": _mask(inv.org_candidate.email)},
                              status=403)
            resp = view(request, Ctx(client, inv, token, slug), *args, **kwargs)
            resp["Cache-Control"] = "no-store"
            # The token is in the URL: never send it to other origins (CDNs etc.). "no-referrer" would also make
            # Chrome send `Origin: null` on our own POST forms, which fails Django's CSRF origin check.
            resp["Referrer-Policy"] = "same-origin"
            return resp

    return never_cache(wrapper)


def _mask(email: str) -> str:
    name, _sep, domain = (email or "").partition("@")
    return (name[:2] + "•••@" + domain) if domain else ""


def _err(code: str, status: int, message: str = "", **extra) -> JsonResponse:
    return JsonResponse({"error": code, "message": message or code, **extra}, status=status)


def runner_api(*, session: bool = True):
    """JSON endpoints: signed-in owner, an attempt, the active session (ACH-04) and RunnerError mapping."""

    def deco(view):
        @wraps(view)
        def wrapper(request, slug, token, *args, **kwargs):
            client = _resolve_client(slug)
            if client.status != "active":
                return _err("unavailable", 503)
            with tenant_context(client):
                inv = _find(token)
                if inv is None:
                    return _err("not_found", 404)
                cand = getattr(request, "candidate", None)
                if cand is None or cand.pk != inv.candidate_id:
                    return _err("signin_required", 401)
                ctx = Ctx(client, inv, token, slug)
                attempt = Attempt.objects.filter(invitation=inv).select_related("assessment").first()
                if attempt is None:
                    return _err("not_started", 409, redirect=ctx.url("landing"))
                if len(request.body or b"") > JSON_MAX_BYTES and not request.FILES:
                    return _err("too_large", 413)
                try:
                    if session:
                        R.guard(attempt, request.headers.get("X-Attempt-Session", ""),
                                ratelimit.client_ip(request))
                    resp = view(request, ctx, attempt, *args, **kwargs)
                except R.RunnerError as exc:
                    extra = {}
                    if exc.code in ("submitted", "time_up"):
                        extra["redirect"] = ctx.url("done")
                    return _err(exc.code, exc.status, exc.message, **extra)
                resp["Cache-Control"] = "no-store"
                return resp

        return wrapper

    return deco


def _body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        raise R.RunnerError("bad_json", 400)
    if not isinstance(data, dict):
        raise R.RunnerError("bad_json", 400)
    return data


# --------------------------------------------------------------------------- page context helpers
def _org():
    from apps.org.models import OrgSettings

    return OrgSettings.get_cached()


def _logo_url(org) -> str:
    if not org.logo_path:
        return ""
    try:
        from apps.core.storage import TenantStorage

        return TenantStorage().signed_url(org.logo_path, 3600)
    except Exception:  # noqa: BLE001
        return ""


def _lang_info(code: str) -> tuple[str, str]:
    try:
        info = translation.get_language_info(code)
        return code, "rtl" if info.get("bidi") else "ltr"
    except KeyError:
        return code or "en", "ltr"


def _rules(profile: dict) -> list[dict]:
    """Monitoring rules shown before start (TST-02), from the frozen profile."""
    rules = []
    if P.layer_on(profile, 1):
        rules.append({"icon": "maximize", "text": _("The test runs in fullscreen. Leaving fullscreen covers the "
                                                     "test until you return, and is recorded.")})
        rules.append({"icon": "eye", "text": _("Switching tabs or windows is recorded. After %(n)s times the test "
                                                 "submits automatically.") % {"n": profile.get("max_focus_events", 3)}})
        if profile.get("block_copy_paste", True):
            rules.append({"icon": "copy", "text": _("Copy, paste, right-click and printing are blocked and "
                                                     "recorded.")})
        if profile.get("detect_second_monitor", True):
            rules.append({"icon": "monitor", "text": _("Use a single screen; extra monitors are detected where your "
                                                       "browser allows it.")})
    if P.layer_on(profile, 2):
        rules.append({"icon": "camera", "text": _("Your camera stays on. Photos are taken every %(s)s seconds.")
                      % {"s": profile.get("snapshot_interval_sec", 45)}})
        if profile.get("mic_check"):
            rules.append({"icon": "mic", "text": _("Your microphone level is checked. Nothing is recorded.")})
    if P.layer_on(profile, 3):
        rules.append({"icon": "monitor", "text": _("Share your entire screen for the whole test.")})
    if P.layer_on(profile, 4):
        if profile.get("shuffle", True):
            rules.append({"icon": "layers", "text": _("Questions and options are in a random order.")})
        if profile.get("per_question_timer"):
            rules.append({"icon": "clock", "text": _("Each question has its own time limit; when it ends, the next "
                                                     "question opens.")})
        if profile.get("no_back_navigation"):
            rules.append({"icon": "arrow-right", "text": _("You cannot go back to earlier questions.")})
    rules.append({"icon": "refresh", "text": _("Answers save automatically. If your browser closes, reopen the link "
                                               "to continue — the timer keeps running.")})
    return rules


def _attempt_of(inv):
    return Attempt.objects.filter(invitation=inv).first()


def _report_allowed(org) -> bool:
    return org.report_mode != "off"


def _base_ctx(ctx: Ctx) -> dict:
    org = _org()
    inv = ctx.invitation
    a = inv.assessment
    content_lang, content_dir = _lang_info(a.language)
    return {"org": org, "logo_url": _logo_url(org), "inv": inv, "assessment": a, "ctx": ctx,
            "role_title": a.jd.title if a.jd_id else "", "hr_contact": org.hr_contact_email or inv.sent_by.email,
            "content_lang": content_lang, "content_dir": content_dir}


# --------------------------------------------------------------------------- S51 landing (TST-02)
@runner_page
def landing(request, ctx: Ctx):
    from apps.assessments.models import InvitationStatus

    inv = ctx.invitation
    attempt = _attempt_of(inv)
    if attempt is not None and attempt.is_open:
        R.ensure_time(attempt)
    if (attempt is not None and not attempt.is_open) or inv.status == InvitationStatus.SUBMITTED:
        return redirect(ctx.url("done"))
    now = timezone.now()
    if attempt is not None:
        state = "in_progress"
    elif inv.status == InvitationStatus.SUPERSEDED:
        state = "superseded"
    elif inv.status == InvitationStatus.EXPIRED or inv.expires_at <= now:
        state = "expired"
    elif inv.consent_declined_at:
        state = "declined"
    else:
        state = "ready"
    a = inv.assessment
    profile = R.frozen_profile(a) if attempt is None else (attempt.proctoring or {})
    org = _org()
    items = list(a.items.select_related("question"))
    coding = sum(1 for it in items if it.section == "coding" or it.question.type == "coding")
    data = _base_ctx(ctx)
    data.update({
        "state": state, "attempt": attempt, "profile": profile, "rules": _rules(profile),
        "question_count": len(items) or a.question_count, "coding_count": coding,
        "proctored": P.needs_system_check(profile), "captures": P.capture_list(profile, org.proctoring_retention_days),
        "retention_days": org.proctoring_retention_days,
    })
    return render(request, "runner/landing.html", data)


def _consent_flag(inv) -> str:
    return f"pmx_consent:{inv.pk}"


@runner_page
@require_POST
def start(request, ctx: Ctx):
    inv = ctx.invitation
    existing = _attempt_of(inv)
    if existing is not None:
        return redirect(ctx.url("test") if existing.is_open else ctx.url("done"))
    if request.POST.get("consent") != "1":
        messages.error(request, _("Please tick the consent box to start."))
        return redirect(ctx.url("landing"))
    profile = R.frozen_profile(inv.assessment)
    proctored = P.needs_system_check(profile)
    if proctored and request.POST.get("system_check") != "1":
        request.session[_consent_flag(inv)] = True
        return redirect(ctx.url("check"))
    photo = request.FILES.get("photo")
    photo_bytes = b""
    if P.layer_on(profile, 2):
        if photo is None:
            messages.error(request, _("Please take a reference photo before starting."))
            return redirect(ctx.url("check"))
        if photo.size > P.REFERENCE_MAX_BYTES:
            messages.error(request, _("The photo is too large."))
            return redirect(ctx.url("check"))
        photo_bytes = photo.read()
        if not P.is_jpeg(photo_bytes):
            messages.error(request, _("The photo must be a JPEG image."))
            return redirect(ctx.url("check"))
    if P.layer_on(profile, 3) and request.POST.get("screen_ok") != "1":
        messages.error(request, _("Please share your entire screen before starting."))
        return redirect(ctx.url("check"))
    org = _org()
    ip = ratelimit.client_ip(request)
    try:
        with transaction.atomic():
            consent = Consent.objects.create(
                invitation=inv, candidate_id=inv.candidate_id, scopes=P.consent_scopes(profile),
                language=(request.LANGUAGE_CODE or "en")[:15],
                retention_days_shown=org.proctoring_retention_days if proctored else None,
                accepted_at=timezone.now(), ip=ip or None, user_agent=request.META.get("HTTP_USER_AGENT", "")[:400])
            attempt = R.start_attempt(inv, ip=ip)
            consent.attempt = attempt
            consent.save(update_fields=["attempt", "updated_at"])
            if photo_bytes:
                P.save_reference_photo(attempt, photo_bytes)
            sc = request.POST.get("screen_count", "")
            detectable = request.POST.get("screens_detectable")
            if sc.isdigit() or detectable in ("0", "1"):
                R.record_environment(attempt, screen_count=int(sc) if sc.isdigit() else None,
                                     second_monitor_detectable=None if detectable not in ("0", "1")
                                     else detectable == "1")
    except R.RunnerError as exc:
        messages.error(request, exc.message)
        return redirect(ctx.url("landing"))
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(ctx.url("check"))
    request.session.pop(_consent_flag(inv), None)
    return redirect(ctx.url("test"))


# --------------------------------------------------------------------------- S56 consent & system check
@runner_page
def check(request, ctx: Ctx):
    inv = ctx.invitation
    attempt = _attempt_of(inv)
    if attempt is not None:
        return redirect(ctx.url("test") if attempt.is_open else ctx.url("done"))
    if inv.status != "pending" or inv.expires_at <= timezone.now():
        return redirect(ctx.url("landing"))
    profile = R.frozen_profile(inv.assessment)
    if not P.needs_system_check(profile):
        return redirect(ctx.url("landing"))
    if not request.session.get(_consent_flag(inv)):
        return redirect(ctx.url("landing"))
    org = _org()
    data = _base_ctx(ctx)
    data.update({"profile": profile, "captures": P.capture_list(profile, org.proctoring_retention_days),
                 "retention_days": org.proctoring_retention_days, "scopes": P.consent_scopes(profile)})
    return render(request, "runner/check.html", data)


@runner_page
@require_POST
def decline(request, ctx: Ctx):
    """PRC-21: declining means the proctored test cannot start; HR is told."""
    inv = ctx.invitation
    if _attempt_of(inv) is not None:
        return redirect(ctx.url("landing"))
    profile = R.frozen_profile(inv.assessment)
    now = timezone.now()
    Consent.objects.create(invitation=inv, candidate_id=inv.candidate_id, scopes=P.consent_scopes(profile),
                           language=(request.LANGUAGE_CODE or "en")[:15], declined_at=now,
                           retention_days_shown=_org().proctoring_retention_days,
                           ip=ratelimit.client_ip(request) or None,
                           user_agent=request.META.get("HTTP_USER_AGENT", "")[:400])
    first = inv.consent_declined_at is None
    inv.consent_declined_at = now
    inv.save(update_fields=["consent_declined_at", "updated_at"])
    if first:
        try:
            P.notify_consent_declined(inv)
        except Exception:  # noqa: BLE001
            log.exception("consent-declined notice failed invitation=%s", inv.pk)
    request.session.pop(_consent_flag(inv), None)
    return redirect(ctx.url("landing"))


# --------------------------------------------------------------------------- S52 / S57 test page
def _js_strings() -> dict:
    return {
        "saving": _("Saving…"), "saved": _("All changes saved"), "offline": _("Offline — answers will sync"),
        "retrying": _("Reconnecting…"), "question_of": _("Question %(n)s of %(t)s"),
        "mark": _("Mark for review"), "unmark": _("Marked for review"), "next": _("Next"), "prev": _("Previous"),
        "finish": _("Finish"), "submit_title": _("Submit your test?"),
        "unanswered": _("You have %(n)s unanswered question(s)."), "all_answered": _("All questions are answered."),
        "marked_count": _("%(n)s question(s) are marked for review."),
        "focus_warning": _("You left the test window. This is recorded (%(n)s of %(t)s). At %(t)s the test "
                           "submits automatically."),
        "fullscreen_title": _("Return to fullscreen"),
        "fullscreen_text": _("The test must stay in fullscreen. Leaving it is recorded."),
        "fullscreen_btn": _("Continue in fullscreen"), "begin_title": _("Ready when you are"),
        "begin_text": _("The test opens in fullscreen. Your timer is already running."),
        "begin_btn": _("Begin test"), "replaced_title": _("Test opened elsewhere"),
        "replaced_text": _("This test is now open in another window or device, so this window has stopped."),
        "replaced_btn": _("Continue in this window"),
        "camera_title": _("Camera needed"), "camera_text": _("Your camera stopped or is covered. The test is paused "
                                                              "until it is back; the timer keeps running."),
        "camera_btn": _("Turn camera back on"), "screen_title": _("Share your entire screen"),
        "screen_text": _("Screen sharing is required for this test. Answering is blocked until you share your "
                         "entire screen; the timer keeps running."),
        "screen_btn": _("Share entire screen"), "screen_wrong": _("Please choose “Entire screen”, not a window or "
                                                                   "tab."),
        "blocked": _("This action is not allowed during the test."), "time_low": _("Less than 5 minutes left"),
        "time_up": _("Time is up — submitting your answers…"), "question_time_up": _("Time for this question has "
                                                                                     "ended."),
        "run": _("Run"), "running": _("Running…"), "submit_code": _("Submit code"), "submitting": _("Submitting…"),
        "runs_left": _("%(n)s runs left"), "submits_left": _("%(n)s submits left"),
        "graded": _("Graded: %(p)s of %(t)s hidden test cases passed."),
        "grading": _("Submitted — grading in progress…"), "pending_regrade": _("Grading is delayed. Your code is "
                                                                                "saved and will be graded."),
        "compile_error": _("Compile error"), "passed": _("Passed"), "failed": _("Failed"),
        "case": _("Case %(n)s"), "input": _("Input"), "expected": _("Expected"), "output": _("Your output"),
        "reset_code": _("Reset to starter code?"), "paste_blocked": _("Paste is disabled in the editor."),
        "editor_loading": _("Loading editor…"), "editor_failed": _("The code editor could not load. Check your "
                                                                    "connection and refresh."),
        "error": _("Something went wrong. Please try again."), "locked": _("This question is closed."),
        "no_back": _("Going back is not allowed in this test."), "paused": _("The test is paused."),
        "second_monitor": _("A second screen was detected. Please disconnect it."),
        "face_none": _("We can't see your face."), "face_many": _("More than one face is visible."),
        "submitted_auto": _("Your test was submitted automatically."),
        "draft_saved": _("Draft saved"), "language": _("Language"),
    }


@runner_page
def test(request, ctx: Ctx):
    inv = ctx.invitation
    attempt = _attempt_of(inv)
    if attempt is None:
        return redirect(ctx.url("landing"))
    if not R.ensure_time(attempt):
        return redirect(ctx.url("done"))
    p = attempt.proctoring or {}
    org = _org()
    data = _base_ctx(ctx)
    api = {name: ctx.url(f"api_{name}") for name in (
        "session", "sync", "goto", "answer", "mark", "events", "snapshot", "pause", "resume", "submit",
        "code_draft", "code_run", "code_submit", "code_submission")}
    api["code_run_result"] = ctx.url("api_code_run_result", run_id="RUNID")
    cfg = {
        "attempt_id": str(attempt.pk), "slug": ctx.slug, "api": api, "done_url": ctx.url("done"),
        "landing_url": ctx.url("landing"), "ws_path": f"/ws/attempt/{attempt.pk}/?s={ctx.slug}",
        "content_lang": data["content_lang"], "content_dir": data["content_dir"],
        "profile": {
            "layer1": P.layer_on(p, 1), "layer2": P.layer_on(p, 2), "layer3": P.layer_on(p, 3),
            "layer4": P.layer_on(p, 4), "max_focus_events": int(p.get("max_focus_events") or 3),
            "block_copy_paste": bool(p.get("block_copy_paste", True)),
            "detect_second_monitor": bool(p.get("detect_second_monitor", True)),
            "snapshot_interval_sec": max(30, min(60, int(p.get("snapshot_interval_sec") or 45))),
            "face_detection": bool(p.get("face_detection", True)), "mic_check": bool(p.get("mic_check")),
            "no_back": R._no_back(attempt), "per_question_timer": R._per_question_on(attempt),
        },
        "i18n": _js_strings(),
    }
    data.update({"attempt": attempt, "cfg": cfg, "brand_color": org.brand_color,
                 "has_coding": attempt.assessment.coding_count > 0 or attempt.questions.filter(
                     question__type="coding").exists()})
    return render(request, "runner/test.html", data)


# --------------------------------------------------------------------------- S53 submitted
@runner_page
def done(request, ctx: Ctx):
    inv = ctx.invitation
    attempt = _attempt_of(inv)
    if attempt is not None and attempt.is_open:
        R.ensure_time(attempt)
        if attempt.is_open:
            return redirect(ctx.url("test"))
    if attempt is None:
        return redirect(ctx.url("landing"))
    org = _org()
    data = _base_ctx(ctx)
    result = getattr(attempt, "result", None) if hasattr(attempt, "result") else None
    data.update({"attempt": attempt, "report_allowed": _report_allowed(org) and result is not None,
                 "report_url": reverse("sharing:report", kwargs={"slug": ctx.slug, "invitation_id": inv.pk})})
    return render(request, "runner/done.html", data)


# --------------------------------------------------------------------------- JSON API
@require_POST
@runner_api(session=False)
def api_session(request, ctx: Ctx, attempt):
    """Handshake: resume this tab's session or take over the attempt (ACH-04)."""
    if not attempt.is_open or not R.ensure_time(attempt):
        raise R.RunnerError("submitted", 409)
    body = _body(request)
    ip = ratelimit.client_ip(request)
    sc = body.get("screen_count")
    R.open_session(attempt, prev_key=str(body.get("prev_key") or "")[:64], ip=ip,
                   user_agent=request.META.get("HTTP_USER_AGENT", ""),
                   fingerprint=str(body.get("fingerprint") or "")[:128], screen_count=sc)
    if ip and attempt.last_ip and ip != attempt.last_ip:
        R.guard(attempt, attempt.active_session_key, ip)
    detectable = body.get("screens_detectable")
    if isinstance(detectable, bool) or isinstance(sc, int):
        env = (attempt.proctoring or {}).get("environment") or {}
        if env.get("second_monitor_detectable") != detectable or (isinstance(sc, int) and sc > 1):
            R.record_environment(attempt, screen_count=sc if isinstance(sc, int) else None,
                                 second_monitor_detectable=detectable if isinstance(detectable, bool) else None)
    return JsonResponse(R.state(attempt))


@require_GET
@runner_api()
def api_sync(request, ctx: Ctx, attempt):
    data = R.sync(attempt)
    if not attempt.is_open:
        data["redirect"] = ctx.url("done")
    return JsonResponse(data)


@require_POST
@runner_api()
def api_goto(request, ctx: Ctx, attempt):
    body = _body(request)
    return JsonResponse({"question": R.serve(attempt, body.get("seq")), "palette": R.palette(attempt),
                         "remaining_ms": R.remaining_ms(attempt)})


@require_POST
@runner_api()
def api_answer(request, ctx: Ctx, attempt):
    body = _body(request)
    return JsonResponse(R.save_answer(attempt, body.get("seq"), body.get("selected"), body.get("time_ms")))


@require_POST
@runner_api()
def api_mark(request, ctx: Ctx, attempt):
    body = _body(request)
    return JsonResponse(R.set_mark(attempt, body.get("seq"), bool(body.get("marked"))))


@require_POST
@runner_api()
def api_events(request, ctx: Ctx, attempt):
    if ratelimit.hit(f"runner-events:{attempt.pk}", 240, 60):
        return _err("rate_limited", 429)
    body = _body(request)
    if not attempt.is_open:
        raise R.RunnerError("submitted", 409)
    data = R.ingest_events(attempt, body.get("events"))
    if data["submitted"]:
        data["redirect"] = ctx.url("done")
    return JsonResponse(data)


@require_POST
@runner_api()
def api_snapshot(request, ctx: Ctx, attempt):
    """PRC-12/13: JPEG to proctoring/<attempt_id>/<ts>.jpg in the client bucket; only the path is stored."""
    if not attempt.is_open:
        raise R.RunnerError("submitted", 409)
    if not P.layer_on(attempt.proctoring, 2):
        return _err("not_enabled", 403)
    if ratelimit.hit(f"runner-snap:{attempt.pk}", 40, 300):
        return _err("rate_limited", 429)
    f = request.FILES.get("file")
    if f is None:
        return _err("no_file", 400)
    if f.size > P.SNAPSHOT_MAX_BYTES:
        return _err("too_large", 413)
    kind = request.POST.get("kind") or "snapshot"
    if kind not in P.IMAGE_TYPES:
        return _err("bad_kind", 400)
    try:
        path = P.save_snapshot(attempt, f.read())
    except ValueError as exc:
        return _err("bad_image", 400, str(exc))
    seq = request.POST.get("seq", "")
    detail = {}
    try:
        detail = json.loads(request.POST.get("detail") or "{}")
    except ValueError:
        detail = {}
    ev = R.record_event(attempt, kind, layer=2, question_seq=int(seq) if seq.isdigit() else None,
                        detail=detail, snapshot_path=path, client_ts=request.POST.get("ts"),
                        client_event_id=(request.POST.get("id") or "")[:64])
    if ev._duplicate and ev.snapshot_path != path:
        from apps.core.storage import TenantStorage

        TenantStorage().delete(path)
    return JsonResponse({"ok": True, "duplicate": ev._duplicate})


@require_POST
@runner_api()
def api_pause(request, ctx: Ctx, attempt):
    body = _body(request)
    reason = str(body.get("reason") or "")
    if reason not in P.PAUSE_REASONS:
        return _err("bad_reason", 400)
    if attempt.is_open:
        P.pause(attempt, reason, question_seq=attempt.current_seq, detail=body.get("detail"))
    return JsonResponse(R.sync(attempt))


@require_POST
@runner_api()
def api_resume(request, ctx: Ctx, attempt):
    if attempt.is_open:
        P.resume(attempt)
    return JsonResponse(R.sync(attempt))


@require_POST
@runner_api()
def api_submit(request, ctx: Ctx, attempt):
    R.submit(attempt, "manual")
    return JsonResponse({"ok": True, "redirect": ctx.url("done")})


@require_POST
@runner_api()
def api_code_draft(request, ctx: Ctx, attempt):
    body = _body(request)
    return JsonResponse(R.save_draft(attempt, body.get("seq"), str(body.get("language") or ""),
                                     body.get("source")))


@require_POST
@runner_api()
def api_code_run(request, ctx: Ctx, attempt):
    body = _body(request)
    return JsonResponse(R.queue_run(attempt, body.get("seq"), str(body.get("language") or ""),
                                    body.get("source")), status=202)


@require_GET
@runner_api()
def api_code_run_result(request, ctx: Ctx, attempt, run_id: str):
    data = R.run_result(attempt, run_id)
    if data is None:
        return _err("not_found", 404)
    return JsonResponse(data)


@require_POST
@runner_api()
def api_code_submit(request, ctx: Ctx, attempt):
    body = _body(request)
    key = request.headers.get("Idempotency-Key") or body.get("idempotency_key") or ""
    return JsonResponse(R.queue_submit(attempt, body.get("seq"), str(body.get("language") or ""),
                                       body.get("source"), str(key)), status=202)


@require_GET
@runner_api()
def api_code_submission(request, ctx: Ctx, attempt):
    from .models import CodingSubmission

    aq = R._aq(attempt, request.GET.get("seq"))
    sub = CodingSubmission.objects.filter(attempt=attempt, question_id=aq.question_id).first()
    return JsonResponse({"submission": R.submission_status(sub)})
