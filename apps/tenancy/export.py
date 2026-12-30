"""Single-schema export with pg_dump (v2 doc 5: moving a client, closing a tenant)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from django.conf import settings
from django.utils import timezone


class ExportError(Exception):
    pass


def default_export_dir() -> Path:
    return Path(os.environ.get("TENANT_EXPORT_DIR", str(Path(settings.BASE_DIR) / "exports")))


def pg_dump_command(schema_name: str, output: Path) -> list[str]:
    db = settings.DATABASES["default"]
    cmd = [os.environ.get("PG_DUMP", "pg_dump"), f"--schema={schema_name}", "--format=custom", "--no-owner",
           f"--file={output}"]
    if db.get("HOST"):
        cmd.append(f"--host={db['HOST']}")
    if db.get("PORT"):
        cmd.append(f"--port={db['PORT']}")
    if db.get("USER"):
        cmd.append(f"--username={db['USER']}")
    cmd.append(db["NAME"])
    return cmd


def export_schema(schema_name: str, slug: str, output: str | Path | None = None) -> Path:
    """Run pg_dump for one schema; return the dump path. Raises ExportError with a readable message."""
    if output:
        out = Path(output)
    else:
        out = default_export_dir() / f"{slug}-{timezone.now():%Y%m%d-%H%M%S}.dump"
    out.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    password = settings.DATABASES["default"].get("PASSWORD")
    if password:
        env["PGPASSWORD"] = password
    try:
        proc = subprocess.run(pg_dump_command(schema_name, out), env=env, capture_output=True, text=True,
                              timeout=3600, check=False)
    except FileNotFoundError:
        raise ExportError("pg_dump executable not found; set the PG_DUMP environment variable")
    except subprocess.TimeoutExpired:
        raise ExportError("pg_dump timed out")
    if proc.returncode != 0:
        raise ExportError(f"pg_dump failed ({proc.returncode}): {proc.stderr.strip()[:1000]}")
    return out
