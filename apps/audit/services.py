"""audit(...) — the one way to write audit_log rows (DAT-01). Never put secrets in detail."""
from __future__ import annotations

from typing import Any

from apps.core.ratelimit import client_ip

from .models import ActorType, AuditLog


def audit(request=None, action: str = "", entity: Any = None, detail: dict | None = None, *,
          actor_type: str | None = None, actor_id=None, actor_email: str = "", entity_type: str = "",
          entity_id: str = "") -> AuditLog:
    user = getattr(request, "user", None) if request is not None else None
    support = getattr(request, "support_session", None) if request is not None else None
    if actor_type is None:
        if support is not None:
            actor_type, actor_email = ActorType.SUPPORT, support.admin_email
        elif user is not None and getattr(user, "is_authenticated", False):
            actor_type, actor_id, actor_email = ActorType.USER, user.pk, user.email
        elif request is not None and getattr(request, "candidate", None) is not None:
            actor_type, actor_id, actor_email = ActorType.CANDIDATE, request.candidate.pk, request.candidate.email
        else:
            actor_type = ActorType.SYSTEM
    if entity is not None and not entity_type:
        entity_type = entity._meta.db_table
        entity_id = str(entity.pk)
    return AuditLog.objects.create(
        actor_type=actor_type, actor_id=actor_id, actor_email=actor_email or "", action=action,
        entity_type=entity_type, entity_id=str(entity_id or ""), detail=detail or {},
        ip=client_ip(request) if request is not None else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:400] if request is not None else ""),
    )
