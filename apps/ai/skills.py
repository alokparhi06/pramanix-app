"""Skill master lookups (PRD 8.1: skills from JD and resume map to one skill master with aliases).

The skill master lives in public `catalog_skills` / `catalog_skill_aliases` (read-only copies synced from the
Product Admin). A name that matches neither is kept as typed and reported once to the Product Admin as a pending
alias through `control_outbox` (type alias_pending).
"""
from __future__ import annotations

import hashlib
import logging
import re
import uuid

from django.conf import settings
from django.core.cache import cache
from django.db import connection

log = logging.getLogger(__name__)

_CACHE_SECONDS = 300
_MAX_LEN = 100


def clean_skill_name(name: str) -> str:
    s = re.sub(r"\s+", " ", str(name or "")).strip().strip(",;:|•·-").strip()
    return s[:_MAX_LEN]


def skill_key(name: str) -> str:
    return clean_skill_name(name).lower()


def _lookup(name: str) -> tuple[str, uuid.UUID | None] | None:
    from apps.catalog.models import CatalogSkill, CatalogSkillAlias

    skill = CatalogSkill.objects.filter(name__iexact=name, is_active=True).only("id", "name").first()
    if skill:
        return skill.name, skill.id
    alias = (CatalogSkillAlias.objects.filter(alias__iexact=name, status="approved", skill__isnull=False,
                                              skill__is_active=True)
             .select_related("skill").first())
    if alias:
        return alias.skill.name, alias.skill.id
    return None


def _queue_alias_pending(name: str) -> None:
    from apps.catalog.models import CatalogSkillAlias
    from apps.control_link.models import ControlOutbox, OutboxType

    key = skill_key(name)
    if not key or CatalogSkillAlias.objects.filter(alias__iexact=name).exists():
        return
    if ControlOutbox.objects.filter(type=OutboxType.ALIAS_PENDING, payload__alias_key=key).exists():
        return
    ControlOutbox.objects.create(type=OutboxType.ALIAS_PENDING, payload={
        "alias": name, "alias_key": key, "install_id": settings.PRAMANIX_INSTALL_ID,
        "schema": getattr(connection, "schema_name", "public"),
    })


def canonical_skill(name: str) -> tuple[str, uuid.UUID | None]:
    """Map a skill name to (canonical name, catalog skill id). Unknown names return (cleaned name, None)."""
    cleaned = clean_skill_name(name)
    if not cleaned:
        return "", None
    ckey = "skill_canon:" + hashlib.md5(skill_key(cleaned).encode("utf-8")).hexdigest()
    hit = cache.get(ckey)
    if hit is not None:
        return hit[0], (uuid.UUID(hit[1]) if hit[1] else None)
    result = _lookup(cleaned)
    if result is None:
        # "Python 3.11" -> "Python", "React 18" -> "React"
        stripped = re.sub(r"\s*v?\d+(?:\.\d+)*\+?$", "", cleaned).strip()
        if stripped and stripped != cleaned:
            result = _lookup(stripped)
    if result is None:
        try:
            _queue_alias_pending(cleaned)
        except Exception:  # outbox unavailable must not break parsing
            log.exception("Could not queue pending alias")
        result = (cleaned, None)
    cache.set(ckey, (result[0], str(result[1]) if result[1] else ""), _CACHE_SECONDS)
    return result


def skill_suggestions(prefix: str, limit: int = 10) -> list[str]:
    """Skill names for autocomplete: names starting with prefix first, then via aliases, then containing it."""
    from apps.catalog.models import CatalogSkill, CatalogSkillAlias

    q = clean_skill_name(prefix)
    limit = max(1, min(int(limit or 10), 50))
    active = CatalogSkill.objects.filter(is_active=True)
    if not q:
        return list(active.order_by("name").values_list("name", flat=True)[:limit])
    out: list[str] = []

    def add(names) -> bool:
        for n in names:
            if n not in out:
                out.append(n)
            if len(out) >= limit:
                return True
        return False

    if add(active.filter(name__istartswith=q).order_by("name").values_list("name", flat=True)[:limit]):
        return out
    if add(CatalogSkillAlias.objects.filter(alias__istartswith=q, status="approved", skill__is_active=True)
           .order_by("alias").values_list("skill__name", flat=True)[:limit]):
        return out
    add(active.filter(name__icontains=q).order_by("name").values_list("name", flat=True)[:limit])
    return out[:limit]
