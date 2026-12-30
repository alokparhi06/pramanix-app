"""Candidate report (SHR-01) and public share links (SHR-02..04).

The snapshot JSON is built once, inside the client schema, when the candidate creates a link. The public
verify page only ever reads ReportShare.snapshot — it never touches a client schema (v2 doc 7.1).
"""
from __future__ import annotations

import io
import logging
import secrets
import string

from django.utils import timezone
from django_tenants.utils import tenant_context

from .models import ReportShare

log = logging.getLogger(__name__)
PUBLIC_ID_ALPHABET = string.ascii_letters + string.digits
OG_BUCKET = "pmx-public"
BAND_ORDER = {"strong": 0, "good": 1, "average": 2, "weak": 3}


def new_public_id() -> str:
    while True:
        pid = "".join(secrets.choice(PUBLIC_ID_ALPHABET) for _ in range(12))
        if not ReportShare.objects.filter(public_id=pid).exists():
            return pid


def _band(pct: float) -> str:
    return "strong" if pct >= 80 else "good" if pct >= 65 else "average" if pct >= 50 else "weak"


def report_data(client, invitation_id, candidate) -> dict | None:
    """Report fields the candidate may see (SHR-01). None when not allowed or not available.

    Never includes questions, answers, integrity or HR comments."""
    from apps.assessments.models import Invitation
    from apps.org.models import OrgSettings
    from apps.testing.models import Attempt, Result

    with tenant_context(client):
        inv = (Invitation.objects.select_related("assessment__jd", "org_candidate")
               .filter(pk=invitation_id, candidate_id=candidate.pk).first())
        if inv is None:
            return None
        org = OrgSettings.get_solo()
        attempt = Attempt.objects.filter(invitation=inv).first()
        result = Result.objects.filter(attempt=attempt).first() if attempt else None
        if org.report_mode == "off" or attempt is None or attempt.is_open or result is None:
            return {"available": False, "org_name": org.org_name, "report_mode": org.report_mode}
        show_score = org.report_mode == "score_band"
        skills = []
        for name, row in (result.skill_scores or {}).items():
            if isinstance(row, dict):
                pct = float(row.get("pct") or row.get("percentage") or 0)
                band = row.get("band") or _band(pct)
            else:
                pct = float(row or 0)
                band = _band(pct)
            item = {"name": str(name), "band": band}
            if show_score:
                item["pct"] = round(pct)
            skills.append(item)
        skills.sort(key=lambda s: (BAND_ORDER.get(s["band"], 9), s["name"].lower()))
        return {
            "available": True,
            "org_name": org.org_name, "brand_color": org.brand_color,
            "assessment_title": inv.assessment.title,
            "role_title": inv.assessment.jd.title if inv.assessment.jd_id else "",
            "candidate_name": candidate.name or inv.org_candidate.name,
            "date": (attempt.submitted_at or attempt.started_at).date().isoformat(),
            "band": result.band, "percentage": round(float(result.percentage)) if show_score else None,
            "report_mode": org.report_mode, "skills": skills, "verification_id": result.verification_id,
            "coding_pending": bool(result.coding_pending),
        }


def active_share(client, invitation_id) -> ReportShare | None:
    return ReportShare.objects.filter(client=client, invitation_id=invitation_id, enabled=True,
                                      revoked_at__isnull=True).first()


def create_share(client, invitation_id, candidate) -> ReportShare | None:
    data = report_data(client, invitation_id, candidate)
    if not data or not data.get("available"):
        return None
    snapshot = {k: v for k, v in data.items() if k != "available"}
    share = ReportShare.objects.filter(client=client, invitation_id=invitation_id).first()
    if share is not None and share.enabled and share.revoked_at is None:
        return share
    if share is None:
        share = ReportShare(client=client, invitation_id=invitation_id, candidate=candidate)
    share.public_id = new_public_id()
    share.candidate = candidate
    share.verification_id = data["verification_id"]
    share.snapshot = snapshot
    share.enabled = True
    share.revoked_at = None
    share.revoked_reason = ""
    share.view_count = 0
    share.og_image_key = ""
    share.save()
    try:
        share.og_image_key = save_og_image(share)
        share.save(update_fields=["og_image_key", "updated_at"])
    except Exception:  # noqa: BLE001 - the preview card is optional
        log.exception("og image failed share=%s", share.pk)
    return share


def revoke_share(share: ReportShare, reason: str = "candidate") -> None:
    if share.revoked_at is None:
        share.enabled = False
        share.revoked_at = timezone.now()
        share.revoked_reason = reason
        share.save(update_fields=["enabled", "revoked_at", "revoked_reason", "updated_at"])
        if share.og_image_key:
            try:
                from apps.core.storage import TenantStorage

                TenantStorage(OG_BUCKET).delete(share.og_image_key)
            except Exception:  # noqa: BLE001
                pass


# --------------------------------------------------------------------------- Open Graph image (1200x627 PNG)
def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    names = (["DejaVuSans-Bold.ttf", "arialbd.ttf", "segoeuib.ttf"] if bold else
             ["DejaVuSans.ttf", "arial.ttf", "segoeui.ttf"])
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _hex(color: str, fallback=(91, 91, 246)):
    try:
        c = color.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except (ValueError, AttributeError):
        return fallback


def render_og_png(snapshot: dict) -> bytes:
    from PIL import Image, ImageDraw

    w, h = 1200, 627
    brand = _hex(snapshot.get("brand_color") or "#5B5BF6")
    img = Image.new("RGB", (w, h), (18, 21, 39))
    draw = ImageDraw.Draw(img)
    for x in range(w):  # diagonal-ish gradient from dark to brand
        t = x / w
        col = tuple(int(18 + (b - 18) * t * 0.85) for b in brand)
        draw.line([(x, 0), (x, h)], fill=col)
    draw.rounded_rectangle([60, 60, w - 60, h - 60], radius=28, outline=(255, 255, 255), width=2)
    white, soft = (255, 255, 255), (220, 224, 240)
    draw.text((100, 100), "PRAMANIX · VERIFIED ASSESSMENT", font=_font(26, True), fill=(20, 184, 166))
    draw.text((100, 160), (snapshot.get("candidate_name") or "")[:40], font=_font(58, True), fill=white)
    draw.text((100, 245), (snapshot.get("assessment_title") or "")[:60], font=_font(34), fill=soft)
    band = str(snapshot.get("band") or "").capitalize()
    pct = snapshot.get("percentage")
    big = f"{band} · {pct}%" if pct is not None else band
    draw.text((100, 330), big, font=_font(84, True), fill=white)
    draw.text((100, 480), f"{snapshot.get('org_name', '')[:50]}  ·  {snapshot.get('date', '')}",
              font=_font(26), fill=soft)
    draw.text((100, 520), f"ID {snapshot.get('verification_id', '')}", font=_font(24), fill=soft)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def save_og_image(share: ReportShare) -> str:
    from apps.core.storage import TenantStorage

    path = f"og/{share.public_id}.png"
    storage = TenantStorage(OG_BUCKET)
    storage.ensure_bucket()
    storage.save(path, render_og_png(share.snapshot), "image/png")
    return path
