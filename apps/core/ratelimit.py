"""Cache-based fixed-window rate limiter for sign-in, OTP and public endpoints."""
from __future__ import annotations

from django.core.cache import cache


def hit(key: str, limit: int, window_seconds: int) -> bool:
    """Count one hit; return True when the caller is over the limit."""
    full = f"rl:{key}"
    if cache.add(full, 1, window_seconds):
        return False
    try:
        count = cache.incr(full)
    except ValueError:
        cache.set(full, 1, window_seconds)
        return False
    return count > limit


def client_ip(request) -> str:
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or "0.0.0.0"
