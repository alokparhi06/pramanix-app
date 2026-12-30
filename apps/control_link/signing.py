"""HMAC request signing shared by pramanix-app and pramanix-admin (v2 doc section 8).

This module has no Django imports so pramanix-admin can copy it verbatim.

Canonical string (UTF-8):   METHOD \\n PATH \\n TIMESTAMP \\n BODY
    METHOD     upper-case HTTP method
    PATH       request path including the query string, exactly as sent (e.g. /api/catalog?since=skills:3)
    TIMESTAMP  unix seconds as a decimal string; also sent in X-Pmx-Timestamp
    BODY       raw request body bytes (empty for GET)
Signature:   lower-case hex HMAC-SHA256 of the canonical string with the install key, sent in X-Pmx-Signature.
Job id:      X-Pmx-Job-Id, any string up to 100 chars, unique per logical operation (retries reuse it).
"""
from __future__ import annotations

import hashlib
import hmac
import time
import uuid

HEADER_TIMESTAMP = "X-Pmx-Timestamp"
HEADER_SIGNATURE = "X-Pmx-Signature"
HEADER_JOB_ID = "X-Pmx-Job-Id"
DEFAULT_MAX_SKEW = 300


def canonical(method: str, path: str, timestamp: str | int, body: bytes | str = b"") -> bytes:
    if isinstance(body, str):
        body = body.encode("utf-8")
    head = f"{method.upper()}\n{path}\n{timestamp}\n".encode()
    return head + (body or b"")


def sign(key: str, method: str, path: str, timestamp: str | int, body: bytes | str = b"") -> str:
    return hmac.new(key.encode("utf-8"), canonical(method, path, timestamp, body), hashlib.sha256).hexdigest()


def signed_headers(key: str, method: str, path: str, body: bytes | str = b"", *, job_id: str | None = None,
                   timestamp: int | None = None) -> dict[str, str]:
    """Headers to attach to an outgoing request. A job id is generated when not given."""
    ts = str(int(timestamp if timestamp is not None else time.time()))
    return {
        HEADER_TIMESTAMP: ts,
        HEADER_SIGNATURE: sign(key, method, path, ts, body),
        HEADER_JOB_ID: job_id or str(uuid.uuid4()),
    }


def verify(key: str, method: str, path: str, timestamp: str | None, body: bytes | str, signature: str | None, *,
           max_skew: int = DEFAULT_MAX_SKEW, now: float | None = None) -> tuple[bool, str]:
    """Return (ok, reason). reason is one of: ok, missing, bad_timestamp, stale, bad_signature."""
    if not key or not timestamp or not signature:
        return False, "missing"
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False, "bad_timestamp"
    current = time.time() if now is None else now
    if abs(current - ts) > max_skew:
        return False, "stale"
    expected = sign(key, method, path, str(ts), body)
    if not hmac.compare_digest(expected, signature.strip().lower()):
        return False, "bad_signature"
    return True, "ok"
