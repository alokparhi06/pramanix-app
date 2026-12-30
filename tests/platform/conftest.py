from __future__ import annotations

import json
import time
import uuid

import pytest
from django.conf import settings
from django.test import Client as HttpClient

from apps.control_link import signing


class InternalApi:
    """Test client that signs requests like pramanix-admin does."""

    def __init__(self, key: str | None = None):
        self.http = HttpClient(HTTP_HOST="localhost")
        self.key = key or settings.INTERNAL_API_KEY

    def call(self, method: str, path: str, body: dict | None = None, *, job_id: str | None = None,
             timestamp: int | None = None, signature: str | None = None, remote_addr: str = "127.0.0.1"):
        raw = b"" if body is None else json.dumps(body).encode()
        headers = signing.signed_headers(self.key, method, path, raw, job_id=job_id or str(uuid.uuid4()),
                                         timestamp=timestamp if timestamp is not None else int(time.time()))
        if signature is not None:
            headers[signing.HEADER_SIGNATURE] = signature
        return self.http.generic(method, path, raw, content_type="application/json", headers=headers,
                                 REMOTE_ADDR=remote_addr)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body, **kw)


@pytest.fixture
def api(db):
    return InternalApi()
