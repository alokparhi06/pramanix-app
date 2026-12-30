"""Realtime channel for the candidate runner: Run / Submit results and pause notices (COD-10).

ws/attempt/<attempt_id>/?s=<client slug>. The candidate cookie session must own the attempt.
HTTP polling stays available as the fallback.
"""
from __future__ import annotations

from http.cookies import SimpleCookie
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer


def _cookie(scope, name: str) -> str:
    for key, value in scope.get("headers", []):
        if key == b"cookie":
            jar = SimpleCookie()
            try:
                jar.load(value.decode("latin-1"))
            except Exception:  # noqa: BLE001
                return ""
            morsel = jar.get(name)
            return morsel.value if morsel else ""
    return ""


@database_sync_to_async
def _authorised(token: str, slug: str, attempt_id: str) -> bool:
    from django.utils import timezone
    from django_tenants.utils import schema_context

    from apps.candidates_global.models import CandidateSession
    from apps.core.security import hash_token
    from apps.tenancy.models import Client

    if not token or not slug:
        return False
    sess = (CandidateSession.objects.select_related("candidate")
            .filter(refresh_token_hash=hash_token(token), revoked_at__isnull=True, expires_at__gt=timezone.now())
            .first())
    if sess is None or not sess.candidate.is_active:
        return False
    client = Client.objects.exclude(schema_name="public").filter(slug=slug).first()
    if client is None:
        return False
    from .models import Attempt

    with schema_context(client.schema_name):
        return Attempt.objects.filter(pk=attempt_id, candidate_id=sess.candidate_id).exists()


class AttemptConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        from django.conf import settings

        from .services.runner import group_name

        attempt_id = str(self.scope["url_route"]["kwargs"]["attempt_id"])
        qs = parse_qs((self.scope.get("query_string") or b"").decode())
        slug = (qs.get("s") or [""])[0]
        token = _cookie(self.scope, settings.CANDIDATE_COOKIE_NAME)
        if not await _authorised(token, slug, attempt_id):
            await self.close(code=4403)
            return
        self.group = group_name(attempt_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        group = getattr(self, "group", None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if isinstance(content, dict) and content.get("type") == "ping":
            await self.send_json({"kind": "pong"})

    async def attempt_message(self, event):
        await self.send_json(event.get("data") or {})
