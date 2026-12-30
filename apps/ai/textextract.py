"""Text extraction from uploaded JD and resume files (PRD JD-01, CAN-01, 8.7).

PDF (pypdf), DOCX (python-docx) and TXT, up to 5 MB, text-based only: image-only (scanned) PDFs are rejected.
`ExtractError` messages are user-facing and translated.
"""
from __future__ import annotations

import io
import re

from django.utils.translation import gettext as _

MAX_BYTES = 5 * 1024 * 1024
MIN_TEXT_CHARS = 30
MAX_TEXT_CHARS = 200_000
ALLOWED_EXTENSIONS = (".pdf", ".docx", ".txt")


class ExtractError(Exception):
    """The file cannot be used; the message is safe to show to the user."""


def _normalise(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_TEXT_CHARS]


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise ExtractError(_("This PDF is password protected. Upload an unprotected file.")) from None
        parts = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                parts.append("")
        return "\n".join(parts)
    except ExtractError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError):
        raise ExtractError(_("This PDF could not be read. It may be damaged.")) from None


def _docx(data: bytes) -> str:
    import zipfile

    from docx import Document

    try:
        doc = Document(io.BytesIO(data))
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        raise ExtractError(_("This Word document could not be read. Save it as .docx and try again.")) from None
    except Exception:
        raise ExtractError(_("This Word document could not be read. Save it as .docx and try again.")) from None
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            cells = []
            for cell in row.cells:
                if cell.text and cell.text not in cells:
                    cells.append(cell.text)
            parts.append(" | ".join(cells))
    for section in doc.sections:
        for p in section.header.paragraphs:
            parts.insert(0, p.text)
    return "\n".join(parts)


def _txt(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def extract_text(filename: str, data: bytes) -> str:
    """Return the plain text of an uploaded file or raise ExtractError."""
    if not data:
        raise ExtractError(_("The file is empty."))
    if len(data) > MAX_BYTES:
        raise ExtractError(_("The file is larger than 5 MB."))
    name = (filename or "").lower().strip()
    if name.endswith(".pdf") or (not name and data.startswith(b"%PDF")):
        if not data.startswith(b"%PDF"):
            raise ExtractError(_("This file is not a valid PDF."))
        text = _normalise(_pdf(data))
        if len(text) < MIN_TEXT_CHARS:
            raise ExtractError(_("This PDF has no readable text (it may be a scanned image). "
                                 "Upload a text-based PDF or a Word document."))
        return text
    if name.endswith(".docx"):
        if not data.startswith(b"PK"):
            raise ExtractError(_("This file is not a valid Word (.docx) document."))
        text = _normalise(_docx(data))
    elif name.endswith(".txt"):
        text = _normalise(_txt(data))
    elif name.endswith(".doc"):
        raise ExtractError(_("Old Word (.doc) files are not supported. Save the file as .docx or PDF."))
    else:
        raise ExtractError(_("Unsupported file type. Upload a PDF, DOCX or TXT file."))
    if len(text) < MIN_TEXT_CHARS:
        raise ExtractError(_("The file does not contain enough text to read."))
    return text
