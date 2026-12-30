"""Generate docs/DATABASE.md from the Django models (schema of record)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pramanix.settings")
import django  # noqa: E402

django.setup()
from django.apps import apps  # noqa: E402
from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402

SHARED = ["tenancy", "candidates_global", "sharing", "catalog", "control_link"]
TENANT = ["accounts", "org", "hiring", "assessments", "testing", "ai", "audit"]


def coltype(f):
    t = f.db_type(connection) or ""
    return t.replace("timestamp with time zone", "timestamptz")


def table(model):
    m = model._meta
    lines = [f"### `{m.db_table}`", ""]
    doc = (model.__doc__ or "").strip().splitlines()
    if doc and not doc[0].startswith(model.__name__ + "("):
        lines += [" ".join(d.strip() for d in doc), ""]
    lines += ["| Column | Type | Null | Notes |", "|---|---|---|---|"]
    for f in m.local_fields:
        notes = []
        if f.primary_key:
            notes.append("PK")
        if f.is_relation and f.related_model:
            notes.append(f"FK → `{f.related_model._meta.db_table}`")
        if getattr(f, "unique", False) and not f.primary_key:
            notes.append("unique")
        if f.choices:
            notes.append("one of: " + ", ".join(str(c[0]) for c in f.choices if c[0] != ""))
        lines.append(f"| `{f.column}` | {coltype(f)} | {'yes' if f.null else ''} | {'; '.join(notes)} |")
    cons = [c.name for c in m.constraints]
    if cons:
        lines += ["", "Constraints: " + ", ".join(f"`{c}`" for c in cons)]
    return "\n".join(lines) + "\n"


out = ["# Pramanix database (generated from models — do not edit by hand)", "",
       "Regenerate: `.venv/Scripts/python.exe db/build_database_doc.py`. SQL files: `db/sql/`.", "",
       "Database `pmx_tenants` (shared install). Schema `public` holds install-wide data; every client gets a",
       "schema `t_<slug>` with the same client tables. A dedicated install has the same layout in its own database.",
       "Client tables never reference another schema: `candidate_id` points to `public.candidates` **by value**.",
       "Conventions: uuid PKs (`gen_random_uuid()`), `timestamptz` UTC, `created_at`/`updated_at`, enums as CHECK constraints,",
       "emails as `citext`, embeddings as `double precision[]` (switch to pgvector later).", ""]
for title, labels in [("public schema (one copy per install)", SHARED), ("client schema (one per client, e.g. t_acme)", TENANT)]:
    out += [f"## {title}", ""]
    for label in labels:
        for model in apps.get_app_config(label).get_models():
            out.append(table(model))
(ROOT / "docs" / "DATABASE.md").write_text("\n".join(out), encoding="utf-8")
print("written", sum(1 for line in out if line.startswith("### ")))
