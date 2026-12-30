"""Branded HR report PDF (RES-02, S61).

WeasyPrint is used when it imports and renders (needs GTK/Pango; usually missing on Windows), otherwise
xhtml2pdf. The template `results/report_pdf.html` uses table layout so both engines render it the same.
The file is stored at reports/<attempt_id>.pdf in the client bucket; downloads reuse it unless the result
or the recommendation changed since it was generated.
"""
from __future__ import annotations

import base64
import io
import logging
import mimetypes

from django.template.loader import render_to_string
from django.utils import timezone

from apps.core.storage import TenantStorage

log = logging.getLogger(__name__)

_weasy_ok: bool | None = None


def report_path(result) -> str:
    return f"reports/{result.attempt_id}.pdf"


def _logo_data_uri(org, allow_svg: bool) -> str:
    if not org.logo_path:
        return ""
    mime = mimetypes.guess_type(org.logo_path)[0] or ""
    if mime == "image/svg+xml" and not allow_svg:
        return ""
    if mime not in ("image/png", "image/jpeg", "image/svg+xml"):
        return ""
    try:
        data = TenantStorage().read(org.logo_path)
    except Exception:  # noqa: BLE001 — a missing logo never blocks the report
        return ""
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _render_html(result, engine: str) -> str:
    from apps.org.models import OrgSettings

    from .report_context import build_report_context

    org = OrgSettings.get_cached()
    ctx = build_report_context(result, for_pdf=True)
    ctx.update({"org": org, "logo_uri": _logo_data_uri(org, allow_svg=engine == "weasyprint"),
                "engine": engine, "generated_at": timezone.now()})
    return render_to_string("results/report_pdf.html", ctx)


def _weasyprint(html: str) -> bytes | None:
    global _weasy_ok
    if _weasy_ok is False:
        return None
    try:
        from weasyprint import HTML  # noqa: PLC0415

        data = HTML(string=html).write_pdf()
        _weasy_ok = True
        return data
    except Exception:  # noqa: BLE001 — OSError when GTK is missing; fall back
        _weasy_ok = False
        log.info("WeasyPrint unavailable, using xhtml2pdf")
        return None


def _xhtml2pdf(html: str) -> bytes:
    from xhtml2pdf import pisa  # noqa: PLC0415

    out = io.BytesIO()
    status = pisa.CreatePDF(html, dest=out, encoding="utf-8")
    if status.err:
        raise RuntimeError("PDF rendering failed")
    return out.getvalue()


def render_pdf(result) -> bytes:
    if _weasy_ok is not False:
        data = _weasyprint(_render_html(result, "weasyprint"))
        if data:
            return data
    return _xhtml2pdf(_render_html(result, "xhtml2pdf"))


def is_stale(result) -> bool:
    if not result.pdf_path or not result.pdf_generated_at:
        return True
    if result.recommended_at and result.recommended_at > result.pdf_generated_at:
        return True
    if result.computed_at and result.computed_at > result.pdf_generated_at:
        return True
    return not TenantStorage().exists(result.pdf_path)


def get_report_pdf(result) -> tuple[bytes, bool]:
    """Return (pdf bytes, regenerated?). Re-download returns the stored file unless it is stale."""
    storage = TenantStorage()
    if not is_stale(result):
        return storage.read(result.pdf_path), False
    data = render_pdf(result)
    path = report_path(result)
    storage.save(path, data, "application/pdf")
    result.pdf_path = path
    result.pdf_generated_at = timezone.now()
    result.save(update_fields=["pdf_path", "pdf_generated_at", "updated_at"])
    return data, True
