"""Signed HTTP calls from this install to the Product Admin (pramanix-admin) API."""
from __future__ import annotations

import json
import logging
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder

from . import signing

log = logging.getLogger("pramanix.control_link")
TIMEOUT_SECONDS = 20


class ControlApiError(Exception):
    pass


def is_configured() -> bool:
    return bool((settings.CONTROL_API_URL or "").strip())


def request(method: str, path: str, *, payload=None, params: dict | None = None, job_id: str | None = None):
    """Send a signed request. Returns the decoded JSON (or {}) or None when CONTROL_API_URL is not set.

    Raises ControlApiError on network errors and non-2xx answers.
    """
    import requests

    if not is_configured():
        log.info("CONTROL_API_URL not set; skipping %s %s", method, path)
        return None
    base = settings.CONTROL_API_URL.rstrip("/")
    full_path = urlsplit(base).path.rstrip("/") + path
    if params:
        full_path += "?" + urlencode(params)
    body = b"" if payload is None else json.dumps(payload, cls=DjangoJSONEncoder, separators=(",", ":")).encode()
    headers = signing.signed_headers(settings.INTERNAL_API_KEY, method, full_path, body, job_id=job_id)
    headers["Content-Type"] = "application/json"
    headers["X-Pmx-Install"] = settings.PRAMANIX_INSTALL_ID
    parts = urlsplit(base)
    url = f"{parts.scheme}://{parts.netloc}{full_path}"
    try:
        resp = requests.request(method, url, data=body or None, headers=headers, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise ControlApiError(f"{method} {path}: {exc.__class__.__name__}: {exc}") from exc
    if resp.status_code >= 300:
        raise ControlApiError(f"{method} {path}: HTTP {resp.status_code} {resp.text[:300]}")
    if not resp.content:
        return {}
    try:
        return resp.json()
    except ValueError as exc:
        raise ControlApiError(f"{method} {path}: invalid JSON") from exc
