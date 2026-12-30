"""Small template helpers for the assessments area."""
from __future__ import annotations

from django import template

register = template.Library()


@register.filter
def letter(index) -> str:
    """0 -> A, 1 -> B ... (option keys)."""
    try:
        return chr(65 + int(index))
    except (TypeError, ValueError):
        return ""


@register.filter
def pvalue_pct(question) -> int | None:
    p = getattr(question, "p_value", None)
    return None if p is None else round(p * 100)


@register.filter
def in_set(value, container) -> bool:
    try:
        return value in container or str(value) in container
    except TypeError:
        return False
