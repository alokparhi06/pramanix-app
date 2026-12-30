import io
import mimetypes

from django.conf import settings
from django.core import signing
from django.db import connection
from django.http import FileResponse, Http404, HttpResponseRedirect, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from .i18n import ALL_LANGUAGE_CODES
from .storage import TenantStorage, read_signed


@require_GET
def health(request):
    with connection.cursor() as cur:
        cur.execute("select 1")
    return JsonResponse({"status": "ok", "version": settings.APP_VERSION, "install": settings.PRAMANIX_INSTALL_ID})


@require_GET
def media_signed(request, token: str):
    """Serves local-storage files for signed URLs (STORAGE_BACKEND=local)."""
    try:
        bucket, path = read_signed(token)
    except signing.BadSignature as exc:
        raise Http404("Link expired") from exc
    storage = TenantStorage(bucket)
    if not storage.exists(path):
        raise Http404
    resp = FileResponse(io.BytesIO(storage.read(path)), content_type=mimetypes.guess_type(path)[0])
    resp["Cache-Control"] = "private, max-age=60"
    return resp


@require_POST
def set_language(request):
    """Store the chosen language on the staff user / candidate and in a cookie."""
    code = request.POST.get("language", "")
    nxt = request.POST.get("next") or "/"
    if not nxt.startswith("/"):
        nxt = "/"
    resp = HttpResponseRedirect(nxt)
    if code in ALL_LANGUAGE_CODES:
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            user.preferred_language = code
            user.save(update_fields=["preferred_language", "updated_at"])
        cand = getattr(request, "candidate", None)
        if cand is not None:
            cand.preferred_language = code
            cand.save(update_fields=["preferred_language", "updated_at"])
        resp.set_cookie(settings.LANGUAGE_COOKIE_NAME, code, max_age=365 * 86400, samesite="Lax")
    return resp
