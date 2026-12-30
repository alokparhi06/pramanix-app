"""S54 candidate report + share link (SHR-01/02), S55 public verify page (SHR-03)."""
from __future__ import annotations

import io
from urllib.parse import quote

from django.contrib import messages
from django.db import connection
from django.db.models import F
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from apps.candidates_global.decorators import candidate_required
from apps.candidates_global.services import invitations_for
from apps.core import ratelimit

from . import services
from .models import ReportShare


def _index_row(request, slug, invitation_id):
    row = invitations_for(request.candidate).filter(client__slug=slug, invitation_id=invitation_id).first()
    if row is None:
        raise Http404
    return row


def _public_url(request, public_id: str) -> str:
    path = reverse("sharing:verify", kwargs={"public_id": public_id})
    tenant = getattr(connection, "tenant", None)
    if tenant is not None and tenant.schema_name != "public":
        return request.build_absolute_uri(path)  # dedicated install: verify on the tenant host
    from apps.core.urls_util import verify_url

    return verify_url(path)


@candidate_required
def report(request, slug, invitation_id):
    row = _index_row(request, slug, invitation_id)
    data = services.report_data(row.client, invitation_id, request.candidate)
    if data is None:
        raise Http404
    share = services.active_share(row.client, invitation_id) if data.get("available") else None
    ctx = {"data": data, "row": row, "share": share, "slug": slug, "invitation_id": invitation_id}
    if share:
        url = _public_url(request, share.public_id)
        ctx.update(share_url=url,
                   linkedin_url="https://www.linkedin.com/sharing/share-offsite/?url=" + quote(url, safe=""))
    return render(request, "sharing/report.html", ctx)


@candidate_required
@require_POST
def share_create(request, slug, invitation_id):
    row = _index_row(request, slug, invitation_id)
    if ratelimit.hit(f"share-create:{request.candidate.pk}", 20, 3600):
        messages.error(request, _("Too many links created. Please try again later."))
    elif services.create_share(row.client, invitation_id, request.candidate) is None:
        messages.error(request, _("This report cannot be shared."))
    else:
        messages.success(request, _("Your public link is ready."))
    return redirect("sharing:report", slug=slug, invitation_id=invitation_id)


@candidate_required
@require_POST
def share_revoke(request, slug, invitation_id):
    row = _index_row(request, slug, invitation_id)
    share = services.active_share(row.client, invitation_id)
    if share is not None and share.candidate_id == request.candidate.pk:
        services.revoke_share(share)
        messages.success(request, _("The public link no longer works."))
    return redirect("sharing:report", slug=slug, invitation_id=invitation_id)


def _noindex(resp):
    resp["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    return resp


@require_GET
def verify(request, public_id: str):
    """Read-only, rate-limited, hidden from search engines; reads only ReportShare.snapshot."""
    ip = ratelimit.client_ip(request)
    if ratelimit.hit(f"verify:{ip}", 60, 60):
        return _noindex(render(request, "sharing/verify.html", {"limited": True}, status=429))
    share = ReportShare.objects.filter(public_id=public_id).first()
    if share is None:
        return _noindex(render(request, "sharing/verify.html", {"missing": True}, status=404))
    live = share.enabled and share.revoked_at is None and bool(share.snapshot)
    if live:
        ReportShare.objects.filter(pk=share.pk).update(view_count=F("view_count") + 1)
    url = request.build_absolute_uri()
    og_image = request.build_absolute_uri(reverse("sharing:og_image", kwargs={"public_id": public_id})) \
        if live and share.og_image_key else ""
    resp = render(request, "sharing/verify.html", {"share": share, "s": share.snapshot if live else {},
                                                    "live": live, "url": url, "og_image": og_image},
                  status=200 if live else 410)
    return _noindex(resp)


@require_GET
def og_image(request, public_id: str):
    share = ReportShare.objects.filter(public_id=public_id, enabled=True, revoked_at__isnull=True).first()
    if share is None or not share.snapshot:
        raise Http404
    from apps.core.storage import TenantStorage

    storage = TenantStorage(services.OG_BUCKET)
    if not share.og_image_key or not storage.exists(share.og_image_key):
        try:
            share.og_image_key = services.save_og_image(share)
            share.save(update_fields=["og_image_key", "updated_at"])
        except Exception:  # noqa: BLE001
            raise Http404
    resp = FileResponse(io.BytesIO(storage.read(share.og_image_key)), content_type="image/png")
    resp["Cache-Control"] = "public, max-age=3600"
    return _noindex(resp)

