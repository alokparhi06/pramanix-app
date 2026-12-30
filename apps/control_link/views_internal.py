"""Internal API /internal/v1/ called by the Product Admin (v2 doc 8). Spec: docs/internal-api-v1.yaml.

Every request: IP allowlist (INTERNAL_API_ALLOWED_IPS), HMAC signature over METHOD\\nPATH\\nTIMESTAMP\\nBODY
(apps.control_link.signing), timestamp skew <= INTERNAL_API_MAX_SKEW_SECONDS. Every write is idempotent by
X-Pmx-Job-Id: a finished job id returns the stored response; one-time secrets (temporary password, support
entry token) are never stored, so a replay returns them as null.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import uuid
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from apps.core.ratelimit import client_ip
from apps.tenancy import ops
from apps.tenancy.models import ClientStatus, InternalJob
from apps.tenancy.services import ProvisioningError, get_client

from . import signing

log = logging.getLogger("pramanix.internal_api")

API_VERSION = "v1"
STALE_RUNNING_JOB = timedelta(minutes=15)
REDACTED_FIELDS = {"temp_password", "token", "entry_url"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str = ""):
        super().__init__(message or code)
        self.status, self.code, self.message = status, code, message or code


def _error(status: int, code: str, message: str = "") -> JsonResponse:
    return JsonResponse({"error": code, "message": message or code}, status=status)


def ip_allowed(ip: str) -> bool:
    allowed = settings.INTERNAL_API_ALLOWED_IPS or []
    if "*" in allowed:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entry in allowed:
        try:
            if addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def _authenticate(request) -> JsonResponse | None:
    if not ip_allowed(client_ip(request)):
        log.warning("internal API refused for IP %s", client_ip(request))
        return _error(403, "ip_not_allowed")
    ok, reason = signing.verify(
        settings.INTERNAL_API_KEY, request.method, request.get_full_path(),
        request.headers.get(signing.HEADER_TIMESTAMP), request.body, request.headers.get(signing.HEADER_SIGNATURE),
        max_skew=settings.INTERNAL_API_MAX_SKEW_SECONDS)
    if not ok:
        log.warning("internal API signature refused (%s) for %s %s", reason, request.method, request.path)
        return _error(401, reason)
    return None


def _json_body(request) -> dict:
    if not request.body:
        return {}
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "invalid_json")
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Body must be a JSON object")
    return data


def _claim_job(job_id: str, action: str, slug: str, body: dict) -> tuple[InternalJob | None, JsonResponse | None]:
    """Return (job to run, None) or (None, stored/conflict response)."""
    with transaction.atomic():
        job = InternalJob.objects.select_for_update().filter(job_id=job_id).first()
        if job is None:
            try:
                with transaction.atomic():
                    job = InternalJob.objects.create(job_id=job_id, action=action, slug=slug, request=body)
            except IntegrityError:
                return None, _error(409, "job_in_progress")
            return job, None
        if job.action != action or job.slug != slug:
            return None, _error(409, "job_id_reused", "This job id was used for a different operation")
        if job.status == "done":
            stored = job.response or {}
            data = dict(stored.get("body") or {})
            data["replayed"] = True
            return None, JsonResponse(data, status=int(stored.get("http_status", 200)))
        if job.status == "running" and timezone.now() - job.updated_at < STALE_RUNNING_JOB:
            return None, _error(409, "job_in_progress")
        job.status, job.error, job.request = "running", "", body
        job.save(update_fields=["status", "error", "request", "updated_at"])
        return job, None


def _finish(job: InternalJob, status: str, http_status: int, body: dict, error: str = "") -> None:
    stored_body = {k: (None if k in REDACTED_FIELDS else v) for k, v in body.items()}
    job.status, job.error, job.finished_at = status, error[:2000], timezone.now()
    job.response = {"http_status": http_status, "body": stored_body}
    job.save(update_fields=["status", "error", "finished_at", "response", "updated_at"])


def internal_endpoint(action: str, methods: tuple[str, ...]):
    """Authenticate, parse, run idempotently by job id, and map errors to JSON."""

    def decorator(fn):
        @csrf_exempt
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            denied = _authenticate(request)
            if denied is not None:
                return denied
            if request.method not in methods:
                return _error(405, "method_not_allowed")
            slug = kwargs.get("slug", "")
            try:
                body = _json_body(request)
            except ApiError as exc:
                return _error(exc.status, exc.code, exc.message)
            if request.method == "GET":
                try:
                    status, data = fn(request, body, *args, **kwargs)
                except ApiError as exc:
                    return _error(exc.status, exc.code, exc.message)
                except ProvisioningError as exc:
                    return _error(404 if str(exc).startswith("Unknown tenant") else 400, "provisioning_error", str(exc))
                return JsonResponse(data, status=status)

            job_id = (request.headers.get(signing.HEADER_JOB_ID) or "").strip()
            if not job_id or len(job_id) > 100:
                return _error(400, "missing_job_id")
            slug = slug or str(body.get("slug", ""))[:63]
            job, stored = _claim_job(job_id, action, slug, body)
            if stored is not None:
                return stored
            try:
                status, data = fn(request, body, *args, **kwargs)
            except ApiError as exc:
                _finish(job, "failed", exc.status, {"error": exc.code, "message": exc.message}, exc.message)
                return _error(exc.status, exc.code, exc.message)
            except ProvisioningError as exc:
                code = 404 if str(exc).startswith("Unknown tenant") else 400
                _finish(job, "failed", code, {"error": "provisioning_error", "message": str(exc)}, str(exc))
                return _error(code, "provisioning_error", str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("internal API %s failed (job %s)", action, job_id)
                _finish(job, "failed", 500, {"error": "server_error"}, f"{exc.__class__.__name__}: {exc}")
                return _error(500, "server_error", exc.__class__.__name__)
            data = {**data, "job_id": job_id, "api_version": API_VERSION}
            _finish(job, "done", status, data)
            return JsonResponse(data, status=status)

        return wrapper

    return decorator


def _require(body: dict, *fields: str) -> None:
    missing = [f for f in fields if not str(body.get(f) or "").strip()]
    if missing:
        raise ApiError(400, "missing_fields", ", ".join(missing))


def _uuid_or_none(value):
    if value in (None, ""):
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise ApiError(400, "invalid_uuid", str(value))


# --------------------------------------------------------------------------- endpoints
@internal_endpoint("tenant.create", ("POST",))
def tenants_create(request, body):
    _require(body, "slug", "name")
    limits = body.get("limits") or {}
    extra = body.get("extra_domains") or []
    if not isinstance(limits, dict) or not isinstance(extra, list):
        raise ApiError(400, "invalid_fields", "limits must be an object, extra_domains a list")
    result = ops.provision(
        str(body["slug"]), str(body["name"])[:200], control_tenant_id=_uuid_or_none(body.get("control_tenant_id")),
        plan_code=str(body.get("plan_code") or "")[:50], limits=limits,
        default_language=str(body.get("default_language") or "en")[:15], extra_domains=[str(d) for d in extra])
    data = ops.tenant_snapshot(result.client)
    data["created"] = result.created
    return (201 if result.created else 200), data


@internal_endpoint("tenant.status", ("GET",))
def tenant_detail(request, body, slug):
    return 200, ops.tenant_snapshot(get_client(slug))


@internal_endpoint("tenant.org_admin", ("POST",))
def tenant_org_admin(request, body, slug):
    _require(body, "email", "name")
    email = str(body["email"]).strip().lower()
    if "@" not in email or len(email) > 254:
        raise ApiError(400, "invalid_email")
    user_id, raw = ops.org_admin(slug, email, str(body["name"]).strip()[:200])
    return (201 if raw else 200), {"slug": slug, "user_id": user_id, "email": email, "created": raw is not None,
                                   "temp_password": raw}


def _status_view(action: str, status: str):
    @internal_endpoint(action, ("POST",))
    def view(request, body, slug):
        client = ops.change_status(slug, status, reason=str(body.get("reason") or ""))
        return 200, ops.tenant_snapshot(client)

    return view


tenant_suspend = _status_view("tenant.suspend", ClientStatus.SUSPENDED)
tenant_reactivate = _status_view("tenant.reactivate", ClientStatus.ACTIVE)
tenant_close = _status_view("tenant.close", ClientStatus.CLOSED)


@internal_endpoint("tenant.plan", ("PUT",))
def tenant_plan(request, body, slug):
    _require(body, "plan_code")
    limits = body.get("limits") or {}
    if not isinstance(limits, dict):
        raise ApiError(400, "invalid_fields", "limits must be an object")
    client = ops.change_plan(slug, str(body["plan_code"])[:50], limits)
    return 200, ops.tenant_snapshot(client)


@internal_endpoint("support.open", ("POST",))
def support_access(request, body):
    _require(body, "slug", "admin_email", "reason")
    try:
        minutes = int(body.get("minutes") or ops.SUPPORT_DEFAULT_MINUTES)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_fields", "minutes must be an integer")
    session, raw, url = ops.open_support_session(
        str(body["slug"]), admin_email=str(body["admin_email"]), reason=str(body["reason"])[:2000], minutes=minutes,
        control_request_id=_uuid_or_none(body.get("control_request_id")))
    return 201, {"slug": session.client.slug, "support_session_id": str(session.pk), "token": raw, "entry_url": url,
                 "starts_at": session.starts_at.isoformat(), "ends_at": session.ends_at.isoformat()}


@internal_endpoint("support.revoke", ("POST",))
def support_revoke(request, body, session_id):
    from apps.tenancy.models import SupportSession

    try:
        session = ops.revoke_support_session(session_id)
    except SupportSession.DoesNotExist:
        raise ApiError(404, "not_found")
    return 200, {"support_session_id": str(session.pk), "revoked_at": session.revoked_at.isoformat()}
