"""Small template helpers used across the design system (see docs/DESIGN_SYSTEM.md)."""
from __future__ import annotations

import json

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

register = template.Library()

STATUS_TONES = {
    "draft": "neutral", "open": "success", "closed": "neutral",
    "added": "neutral", "scanned": "info", "assessment_sent": "accent", "in_progress": "warning",
    "submitted": "info", "shortlisted": "success", "rejected": "danger",
    "generating": "warning", "review": "accent", "approved": "success", "archived": "neutral",
    "pending": "warning", "expired": "neutral", "superseded": "neutral",
    "active": "success", "invited": "info", "deactivated": "neutral", "suspended": "danger",
    "retired": "neutral", "passed": "success", "failed": "danger", "needs_fix": "danger",
    "strong": "success", "good": "info", "average": "warning", "weak": "danger",
    "high": "success", "medium": "warning", "low": "danger", "info": "neutral",
    "queued": "neutral", "running": "warning", "done": "success", "error": "danger",
    "graded": "success", "pending_regrade": "warning", "parsed": "success",
    "core": "accent", "nice": "neutral", "ai": "accent", "bank": "info", "manual": "neutral",
}


@register.simple_tag
def badge(value, label=None, tone=None):
    if value in (None, ""):
        return ""
    key = str(value).lower()
    tone = tone or STATUS_TONES.get(key, "neutral")
    text = label or _(str(value).replace("_", " ").capitalize())
    return format_html('<span class="badge badge-{}">{}</span>', tone, text)


@register.simple_tag
def icon(name, size=18, cls=""):
    return format_html(
        '<svg class="icon {}" width="{}" height="{}" aria-hidden="true"><use href="#i-{}"></use></svg>',
        cls, size, size, name,
    )


@register.filter
def pct(value, digits=0):
    try:
        return f"{float(value):.{int(digits)}f}%"
    except (TypeError, ValueError):
        return "–"


@register.filter
def get_item(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


@register.filter
def to_json(value):
    return mark_safe(json.dumps(value, default=str).replace("</", "<\\/"))


@register.filter
def initials(name):
    parts = [p for p in str(name or "").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


@register.simple_tag(takes_context=True)
def active_nav(context, prefix):
    request = context.get("request")
    if not request:
        return ""
    if prefix == "/":
        return "is-active" if request.path == "/" else ""
    return "is-active" if request.path.startswith(prefix) else ""


@register.inclusion_tag("components/score_ring.html")
def score_ring(value, size=96, label=""):
    try:
        v = max(0.0, min(100.0, float(value)))
    except (TypeError, ValueError):
        v = 0.0
    tone = "success" if v >= 80 else "info" if v >= 65 else "warning" if v >= 50 else "danger"
    circumference = 282.7
    return {"value": round(v), "size": size, "label": label, "tone": tone,
            "offset": round(circumference - v / 100 * circumference, 1), "circ": circumference}
