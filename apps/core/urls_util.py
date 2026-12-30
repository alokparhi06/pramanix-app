"""Build absolute links to tenant, candidate and verify hosts."""
from __future__ import annotations

from django.conf import settings


def _host(host: str) -> str:
    port = settings.PRAMANIX_PORT
    if port and port not in ("80", "443"):
        return f"{settings.PRAMANIX_SCHEME}://{host}:{port}"
    return f"{settings.PRAMANIX_SCHEME}://{host}"


def tenant_url(slug: str, path: str = "/") -> str:
    return _host(f"{slug}.{settings.PRAMANIX_BASE_DOMAIN}") + path


def candidate_url(path: str = "/") -> str:
    return _host(settings.PRAMANIX_CANDIDATE_HOST) + path


def verify_url(path: str = "/") -> str:
    return _host(settings.PRAMANIX_VERIFY_HOST) + path
