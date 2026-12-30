"""Text extraction (PDF/DOCX/TXT) and skill canonicalisation."""
from __future__ import annotations

import io

import pytest

from apps.ai.textextract import ExtractError, extract_text

SAMPLE = "Priya Sharma, Senior Python developer with 6 years of Django and PostgreSQL experience."


def _pdf(text: str | None) -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    if text:
        c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def _docx(text: str) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Skills"
    table.rows[0].cells[1].text = "Kubernetes"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_pdf_docx_txt():
    assert "Senior Python developer" in extract_text("cv.pdf", _pdf(SAMPLE))
    out = extract_text("cv.DOCX", _docx(SAMPLE))
    assert "Django" in out and "Kubernetes" in out
    assert extract_text("jd.txt", SAMPLE.encode("utf-8")) == SAMPLE
    assert "Priya" in extract_text("jd.txt", ("﻿" + SAMPLE).encode("utf-16"))


def test_rejections():
    with pytest.raises(ExtractError):
        extract_text("scan.pdf", _pdf(None))  # image-only / no text
    with pytest.raises(ExtractError):
        extract_text("big.pdf", b"%PDF" + b"0" * (5 * 1024 * 1024))
    with pytest.raises(ExtractError):
        extract_text("cv.doc", b"anything at all here")
    with pytest.raises(ExtractError):
        extract_text("cv.png", b"\x89PNG....")
    with pytest.raises(ExtractError):
        extract_text("fake.pdf", b"not a pdf")
    with pytest.raises(ExtractError):
        extract_text("broken.docx", b"PK\x03\x04garbage")
    with pytest.raises(ExtractError):
        extract_text("empty.txt", b"")


@pytest.mark.django_db
def test_canonical_skill(catalog):
    from apps.ai.skills import canonical_skill, skill_suggestions
    from apps.catalog.models import CatalogSkill
    from apps.control_link.models import ControlOutbox

    net = CatalogSkill.objects.get(name=".NET")
    for alias in (".NET Core", "dotnet", "ASP.NET", ".net"):
        assert canonical_skill(alias) == (".NET", net.id)
    assert canonical_skill("k8s")[0] == "Kubernetes"
    assert canonical_skill("Python 3.11")[0] == "Python"
    name, cid = canonical_skill("  Quantum   Basket Weaving ")
    assert (name, cid) == ("Quantum Basket Weaving", None)
    from django.core.cache import cache

    cache.clear()
    canonical_skill("quantum basket weaving")
    rows = ControlOutbox.objects.filter(type="alias_pending", payload__alias_key="quantum basket weaving")
    assert rows.count() == 1
    assert "PostgreSQL" in skill_suggestions("postg")
    assert skill_suggestions("Postgres")[0] == "PostgreSQL"
    assert len(skill_suggestions("", limit=5)) == 5
