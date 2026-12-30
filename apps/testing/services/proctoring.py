"""Proctoring runtime for the candidate runner (PRD 7.14, 8.9; CONTRACTS candidate area).

The browser does the heavy work (face detection, audio level); the server validates and stores events and
image files. Only event types from PRD 8.9 are accepted, and only from layers switched on for the attempt.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import UTC

from django.db import connection
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.storage import TenantStorage

log = logging.getLogger(__name__)

#: type -> (layer, severity). PRD 8.9.
EVENT_SPECS: dict[str, tuple[int, str]] = {
    "fullscreen_exit": (1, "medium"),
    "tab_switch": (1, "medium"),
    "window_blur": (1, "medium"),
    "paste_attempt": (1, "low"),
    "copy_attempt": (1, "low"),
    "right_click": (1, "low"),
    "shortcut_blocked": (1, "low"),
    "large_insert": (1, "medium"),
    "second_monitor": (1, "high"),
    "session_replaced": (1, "high"),
    "ip_change": (1, "high"),
    "fast_answer": (4, "low"),
    "no_face": (2, "high"),
    "multiple_faces": (2, "high"),
    "looking_away": (2, "medium"),
    "voice_detected": (2, "medium"),
    "camera_stopped": (2, "high"),
    "screen_share_stopped": (3, "high"),
    "snapshot": (2, "info"),
}
FOCUS_TYPES = frozenset({"tab_switch", "window_blur"})
#: raised by the server only — never accepted from the browser
SERVER_ONLY = frozenset({"session_replaced", "ip_change", "fast_answer", "snapshot"})
#: Must-level anti-cheating (ACH-04/05) recorded whatever the profile says
ALWAYS_ON = frozenset({"session_replaced", "ip_change"})
#: image events that come with a snapshot upload
IMAGE_TYPES = frozenset({"snapshot", "no_face", "multiple_faces", "looking_away"})

SNAPSHOT_MAX_BYTES = 64 * 1024  # PRC-24: target 640x480 JPEG under 50 KB; hard cap with headroom
REFERENCE_MAX_BYTES = 400 * 1024
DETAIL_MAX_CHARS = 2000


def layer_on(profile: dict, layer: int) -> bool:
    profile = profile or {}
    return bool({1: profile.get("layer1_enabled", True), 2: profile.get("layer2_enabled", False),
                 3: profile.get("layer3_enabled", False), 4: profile.get("layer4_enabled", True)}.get(layer))


def event_allowed(profile: dict, event_type: str) -> bool:
    spec = EVENT_SPECS.get(event_type)
    if spec is None:
        return False
    if event_type in ALWAYS_ON:
        return True
    return layer_on(profile, spec[0])


def clean_detail(detail) -> dict:
    """Keep small, flat JSON only (PRD 8.7 payload limits)."""
    if not isinstance(detail, dict):
        return {}
    out = {}
    for k, v in list(detail.items())[:20]:
        key = str(k)[:40]
        if isinstance(v, (bool, int, float)) or v is None:
            out[key] = v
        else:
            out[key] = str(v)[:300]
    if len(json.dumps(out)) > DETAIL_MAX_CHARS:
        return {"truncated": True}
    return out


def parse_client_ts(value):
    """ISO string or epoch milliseconds -> aware datetime (None when absent or absurd)."""
    if value in (None, ""):
        return None
    from datetime import datetime

    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            ts = datetime.fromtimestamp(float(value) / 1000.0, tz=UTC)
        else:
            from django.utils.dateparse import parse_datetime

            ts = parse_datetime(str(value))
            if ts is None:
                return None
            if timezone.is_naive(ts):
                ts = ts.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None
    now = timezone.now()
    if abs((now - ts).total_seconds()) > 86400:
        return None
    return ts


# --------------------------------------------------------------------------- media
def _storage() -> TenantStorage:
    return TenantStorage()


def is_jpeg(data: bytes) -> bool:
    return len(data) > 4 and data[:3] == b"\xff\xd8\xff"


def save_snapshot(attempt, data: bytes) -> str:
    """Store a JPEG under proctoring/<attempt_id>/<ts>.jpg in the client's bucket; return the path only."""
    if not is_jpeg(data):
        raise ValueError(_("Snapshot must be a JPEG image."))
    if len(data) > SNAPSHOT_MAX_BYTES:
        raise ValueError(_("Snapshot is too large."))
    path = f"proctoring/{attempt.pk}/{int(time.time() * 1000)}.jpg"
    _storage().save(path, data, "image/jpeg")
    return path


def save_reference_photo(attempt, data: bytes) -> str:
    if not is_jpeg(data):
        raise ValueError(_("The photo must be a JPEG image."))
    if len(data) > REFERENCE_MAX_BYTES:
        raise ValueError(_("The photo is too large."))
    path = f"proctoring/{attempt.pk}/reference.jpg"
    _storage().save(path, data, "image/jpeg")
    attempt.reference_photo_path = path
    attempt.save(update_fields=["reference_photo_path", "updated_at"])
    return path


# --------------------------------------------------------------------------- pause / resume (PRC-15, PRC-17)
PAUSE_REASONS = {"camera_stopped": 2, "screen_share_stopped": 3}


def pause(attempt, reason: str, *, question_seq=None, detail=None) -> None:
    """Camera or screen share stopped: block answering until restored. The timer keeps running."""
    from apps.testing.models import ProctoringStatus

    from .runner import record_event

    if reason not in PAUSE_REASONS or not layer_on(attempt.proctoring, PAUSE_REASONS[reason]):
        return
    if attempt.proctoring_status != ProctoringStatus.PAUSED or attempt.paused_reason != reason:
        attempt.proctoring_status = ProctoringStatus.PAUSED
        attempt.paused_reason = reason
        attempt.save(update_fields=["proctoring_status", "paused_reason", "updated_at"])
        record_event(attempt, reason, layer=PAUSE_REASONS[reason], question_seq=question_seq,
                     detail=clean_detail(detail))


def resume(attempt) -> None:
    from apps.testing.models import ProctoringStatus

    if attempt.proctoring_status == ProctoringStatus.PAUSED:
        attempt.proctoring_status = ProctoringStatus.ACTIVE
        attempt.paused_reason = ""
        attempt.save(update_fields=["proctoring_status", "paused_reason", "updated_at"])


# --------------------------------------------------------------------------- consent (TST-02, PRC-21)
def consent_scopes(profile: dict) -> dict:
    profile = profile or {}
    l2 = layer_on(profile, 2)
    return {"events": layer_on(profile, 1), "camera": l2, "microphone": bool(l2 and profile.get("mic_check")),
            "screen": layer_on(profile, 3)}


def needs_system_check(profile: dict) -> bool:
    return layer_on(profile, 2) or layer_on(profile, 3)


def capture_list(profile: dict, retention_days: int) -> list[dict]:
    """Exactly what is captured, why, who sees it, how long (PRC-21). Rendered on S51 and S56."""
    scopes = consent_scopes(profile)
    items = []
    if scopes["events"]:
        items.append({"icon": "activity", "title": _("Browser activity"),
                      "what": _("Leaving fullscreen, switching tabs or windows, blocked copy, paste and "
                                "right-click, the question number and time of each event."),
                      "why": _("To show the organisation whether the test was taken without outside help.")})
    if scopes["camera"]:
        items.append({"icon": "camera", "title": _("Camera"),
                      "what": _("A reference photo before you start and a small photo every %(s)s seconds. "
                                "Face checks run only in your browser.") % {
                          "s": (profile or {}).get("snapshot_interval_sec", 45)},
                      "why": _("To confirm it is you taking the test, alone.")})
    if scopes["microphone"]:
        items.append({"icon": "mic", "title": _("Microphone level"),
                      "what": _("Only the sound level is measured in your browser. No audio is recorded or "
                                "uploaded."),
                      "why": _("To notice sustained speaking during the test.")})
    if scopes["screen"]:
        items.append({"icon": "monitor", "title": _("Screen sharing"),
                      "what": _("You share your entire screen. We check that sharing stays on; the screen is "
                                "not recorded."),
                      "why": _("To make sure no other application is used during the test.")})
    for it in items:
        it["who"] = _("Recruiters of this organisation who can see your result.")
        it["retention"] = _("Photos are deleted after %(d)s days; activity events are kept with your result.") % {
            "d": retention_days} if it["icon"] == "camera" else _("Kept with your result under the "
                                                                    "organisation's retention policy.")
    return items


def notify_consent_declined(invitation) -> None:
    """9.2 'Proctoring consent declined' to the HR owner."""
    from apps.core.emails import send_email
    from apps.core.urls_util import tenant_url
    from apps.org.models import OrgSettings

    owner = invitation.sent_by
    if owner is None or not owner.email:
        return
    org = OrgSettings.get_cached()
    tenant = getattr(connection, "tenant", None)
    slug = getattr(tenant, "slug", "")
    send_email(owner.email, _("Proctoring consent declined: %(name)s") % {"name": invitation.org_candidate.name},
               "consent_declined", {
                   "candidate_name": invitation.org_candidate.name, "assessment_title": invitation.assessment.title,
                   "org_name": org.org_name, "brand_color": org.brand_color,
                   "link": tenant_url(slug, "/") if slug else ""},
               language=getattr(owner, "preferred_language", "") or None)
