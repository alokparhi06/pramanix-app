"""Integrity score from proctoring events (PRD 8.4, 8.9; ACH-06).

Starts at 100 and drops by the organisation's weight for every *counted* event. Repeated events of the same
type within 30 seconds of the last counted one count once for the score, but every event stays in the
timeline. Floor 0. Labels: High 80+, Medium 55 to 79, Low below 55.

Integrity is a signal for HR only: it never changes the score, pass or fail, or any status (PRC-20).
"""
from __future__ import annotations

from datetime import timedelta

from django.utils.translation import gettext_lazy as _

DEDUPE_WINDOW = timedelta(seconds=30)
#: event types that are informational only and never appear in the flag counts
NON_FLAG_TYPES = frozenset({"snapshot"})

INTEGRITY_LABELS = {"high": _("High"), "medium": _("Medium"), "low": _("Low")}

EVENT_LABELS = {
    "fullscreen_exit": _("Left fullscreen"),
    "tab_switch": _("Switched tab"),
    "window_blur": _("Window lost focus"),
    "paste_attempt": _("Paste attempt blocked"),
    "copy_attempt": _("Copy attempt blocked"),
    "right_click": _("Right-click blocked"),
    "shortcut_blocked": _("Blocked shortcut"),
    "large_insert": _("Large text insert in editor"),
    "second_monitor": _("Second monitor detected"),
    "session_replaced": _("Second device or browser"),
    "ip_change": _("IP address changed"),
    "fast_answer": _("Very fast answer"),
    "no_face": _("No face visible"),
    "multiple_faces": _("More than one face"),
    "looking_away": _("Looking away"),
    "voice_detected": _("Voice detected"),
    "camera_stopped": _("Camera stopped"),
    "screen_share_stopped": _("Screen sharing stopped"),
    "snapshot": _("Periodic snapshot"),
}


def event_label(event_type: str) -> str:
    return str(EVENT_LABELS.get(event_type, event_type.replace("_", " ").capitalize()))


def label_for(score: int) -> str:
    from apps.testing.models import IntegrityLabel

    if score >= 80:
        return IntegrityLabel.HIGH
    if score >= 55:
        return IntegrityLabel.MEDIUM
    return IntegrityLabel.LOW


def weights_for(attempt) -> dict:
    """Weights frozen on the attempt's proctoring profile when present, else the organisation's current ones."""
    from apps.org.models import DEFAULT_INTEGRITY_WEIGHTS, OrgSettings

    weights = dict(DEFAULT_INTEGRITY_WEIGHTS)
    frozen = (attempt.proctoring or {}).get("integrity_weights") if isinstance(attempt.proctoring, dict) else None
    source = frozen if isinstance(frozen, dict) and frozen else (OrgSettings.get_cached().integrity_weights or {})
    for key, value in source.items():
        try:
            weights[key] = max(0, int(value))
        except (TypeError, ValueError):
            continue
    return weights


def integrity_for(attempt) -> tuple[int, str, dict]:
    """Return (score 0..100, label, {event_type: count}) and persist counted / weight_applied on the events."""
    from apps.testing.models import ProctoringEvent

    weights = weights_for(attempt)
    events = list(ProctoringEvent.objects.filter(attempt=attempt).order_by("server_ts", "id"))
    last_counted: dict[str, object] = {}
    flags: dict[str, int] = {}
    deduction = 0
    changed = []
    for ev in events:
        if ev.type not in NON_FLAG_TYPES:
            flags[ev.type] = flags.get(ev.type, 0) + 1
        weight = weights.get(ev.type, 0)
        counted = False
        if weight > 0:
            prev = last_counted.get(ev.type)
            if prev is None or ev.server_ts - prev >= DEDUPE_WINDOW:
                counted = True
                last_counted[ev.type] = ev.server_ts
                deduction += weight
        applied = weight if counted else 0
        if ev.counted != counted or ev.weight_applied != applied:
            ev.counted, ev.weight_applied = counted, applied
            changed.append(ev)
    if changed:
        ProctoringEvent.objects.bulk_update(changed, ["counted", "weight_applied"])
    score = max(0, 100 - deduction)
    return score, str(label_for(score)), flags
