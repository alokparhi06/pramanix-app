"""Hiring test helpers: deterministic stand-ins for apps.ai functions (monkeypatched, tests only) and file builders."""
from __future__ import annotations

import importlib
import io
import sys
import types
from decimal import Decimal

import pytest


def make_pdf(text: str | None) -> bytes:
    """Minimal one-page PDF. text=None gives a page with no text (like a scanned image)."""
    content = b"" if text is None else (
        b"BT /F1 12 Tf 72 720 Td (" + text.replace("(", "").replace(")", "").encode("latin-1") + b") Tj ET")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_docx(text: str) -> bytes:
    import docx

    d = docx.Document()
    for line in text.splitlines():
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _module(monkeypatch, name):
    try:
        return importlib.import_module(name)
    except ImportError:
        mod = types.ModuleType(name)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod


class StubExtractError(Exception):
    pass


def _stub_extract_text(filename, data):
    name = filename.lower()
    if len(data) > 5 * 1024 * 1024:
        raise StubExtractError("The file is larger than 5 MB.")
    if name.endswith(".txt"):
        return data.decode("utf-8", "replace")
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        if not text.strip():
            raise StubExtractError("This PDF has no text layer (image-only).")
        return text
    if name.endswith(".docx"):
        import docx

        return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    raise StubExtractError("Unsupported file type.")


@pytest.fixture
def ai(monkeypatch, settings, tmp_path):
    """Deterministic AI layer. Records calls in the returned namespace."""
    settings.MEDIA_ROOT = str(tmp_path / "media")
    calls = types.SimpleNamespace(jobs=[], parsed=[], matched=[])

    from apps.ai.models import AiJob

    def start_job(kind, target, params=None, user=None):
        job = AiJob.objects.create(kind=kind, target_type=target._meta.db_table if target is not None else "",
                                   target_id=getattr(target, "pk", None), params=params or {}, created_by=user)
        calls.jobs.append(job)
        return job

    def parse_resume(oc):
        from apps.hiring.models import CandidateSkill, ParseStatus

        oc.parsed = {"summary": "Backend developer", "roles": [{"title": "Engineer", "company": "Initech"}]}
        oc.parse_status = ParseStatus.PARSED
        if oc.total_experience_years is None:
            oc.total_experience_years = Decimal("4")
        oc.save()
        CandidateSkill.objects.get_or_create(org_candidate=oc, skill_name="Python", defaults={"years": Decimal("3")})
        calls.parsed.append(oc.pk)

    def compute_match(app):
        jd_sk = {s.skill_name.lower() for s in app.jd.skills.all()}
        oc_sk = {s.skill_name.lower() for s in app.org_candidate.skills.all()}
        matched = sorted(jd_sk & oc_sk)
        missing = sorted(jd_sk - oc_sk)
        core = 50 * len(matched) / len(jd_sk) if jd_sk else 0
        app.match_score = round(core + 10)
        app.match_breakdown = {"parts": {"core": core, "nice": 0, "experience": 10, "depth": 0, "semantic": 0},
                               "matched": matched, "partial": [], "missing": missing}
        app.save(update_fields=["match_score", "match_breakdown"])
        calls.matched.append(app.pk)

    jobs = _module(monkeypatch, "apps.ai.jobs")
    monkeypatch.setattr(jobs, "start_job", start_job, raising=False)
    services = _module(monkeypatch, "apps.ai.services")
    monkeypatch.setattr(services, "parse_resume", parse_resume, raising=False)
    monkeypatch.setattr(services, "compute_match", compute_match, raising=False)
    skills = _module(monkeypatch, "apps.ai.skills")
    monkeypatch.setattr(skills, "canonical_skill", lambda n: (n.strip(), None), raising=False)
    monkeypatch.setattr(skills, "skill_suggestions",
                        lambda p, limit=10: [s for s in ["Python", "PostgreSQL", "Django"]
                                             if s.lower().startswith(p.lower())][:limit], raising=False)
    te = _module(monkeypatch, "apps.ai.textextract")
    if not hasattr(te, "extract_text"):
        monkeypatch.setattr(te, "ExtractError", StubExtractError, raising=False)
        monkeypatch.setattr(te, "extract_text", _stub_extract_text, raising=False)
    return calls


@pytest.fixture
def make_jd(tenant):
    def factory(owner, title="Backend Engineer", skills=("Python",), status="draft", **kw):
        from apps.hiring.models import JdSkill, JobDescription

        jd = JobDescription.objects.create(title=title, description_text="We need Python and SQL.", owner=owner,
                                           status=status, **kw)
        for s in skills:
            JdSkill.objects.create(jd=jd, skill_name=s)
        return jd

    return factory


@pytest.fixture
def make_oc(tenant):
    def factory(owner, email="cand@example.com", name="Cara Candidate", **kw):
        from apps.hiring.models import OrgCandidate

        return OrgCandidate.objects.create(email=email, name=name, owner=owner, **kw)

    return factory
