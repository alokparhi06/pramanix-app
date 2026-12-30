"""Attach request.candidate from the candidate session cookie (works on public and tenant hosts)."""
from __future__ import annotations

from django.conf import settings
from django.utils import timezone

from apps.core.security import hash_token


class CandidateAuthMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.candidate = None
        request.candidate_session = None
        token = request.COOKIES.get(settings.CANDIDATE_COOKIE_NAME)
        if token:
            from .models import CandidateSession

            sess = (
                CandidateSession.objects.select_related("candidate")
                .filter(refresh_token_hash=hash_token(token), revoked_at__isnull=True,
                        expires_at__gt=timezone.now())
                .first()
            )
            if sess and sess.candidate.is_active:
                request.candidate = sess.candidate
                request.candidate_session = sess
        return self.get_response(request)
