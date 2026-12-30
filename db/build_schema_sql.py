"""Build the SQL files the DBA runs on a PostgreSQL server.

Builds a throw-away database on the PRIVATE dev cluster (DB_HOST/DB_PORT from .env, default
localhost:5499), applies every Django migration (public schema + one demo tenant schema), loads
the default catalog, then dumps it with pg_dump into:

    db/sql/00_create_role_and_database.sql   run as superuser (postgres)
    db/sql/01_pramanix_schema.sql            run as pmx_app inside database pmx_tenants

Usage:  .venv/Scripts/python.exe db/build_schema_sql.py [--demo-slug demo]
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "db" / "sql"
BUILD_DB = "pmx_schema_build"
PG_BIN = Path(os.environ.get("PG_BIN", r"C:\Program Files\PostgreSQL\18\bin"))


def pg(tool: str) -> str:
    exe = PG_BIN / (tool + (".exe" if os.name == "nt" else ""))
    return str(exe) if exe.exists() else (shutil.which(tool) or tool)


def run(cmd: list[str], env: dict | None = None, capture: bool = False) -> str:
    print("  $", " ".join(cmd[:3]), "...")
    res = subprocess.run(cmd, env=env, check=True, text=True, capture_output=capture, encoding="utf-8")
    return res.stdout if capture else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo-slug", default="demo")
    args = ap.parse_args()

    host, port = os.environ.get("DB_HOST", "localhost"), os.environ.get("DB_PORT", "5499")
    if port == "5432":
        sys.exit("Refusing to build on port 5432 (that is the real server). Use the private dev cluster.")
    psql = [pg("psql"), "-h", host, "-p", port, "-U", "postgres", "-v", "ON_ERROR_STOP=1"]
    print(f"[1/4] recreate {BUILD_DB} on {host}:{port}")
    run(psql + ["-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {BUILD_DB} WITH (FORCE)"])
    run(psql + ["-d", "postgres", "-c", f"CREATE DATABASE {BUILD_DB} ENCODING 'UTF8' TEMPLATE template0"])

    env = {**os.environ, "DB_NAME": BUILD_DB, "DB_HOST": host, "DB_PORT": port, "DB_USER": "postgres",
           "DB_PASSWORD": "", "DJANGO_DEBUG": "true"}
    py = sys.executable
    manage = str(ROOT / "manage.py")
    print("[2/4] migrate public schema + seed catalog + demo tenant")
    run([py, manage, "migrate_schemas", "--shared", "-v", "0"], env=env)
    if (ROOT / "apps" / "ai" / "management" / "commands" / "load_default_catalog.py").exists():
        run([py, manage, "load_default_catalog"], env=env)
    run([py, manage, "seed_demo", "--slug", args.demo_slug], env=env)

    print("[3/4] pg_dump")
    dump = run([pg("pg_dump"), "-h", host, "-p", port, "-U", "postgres", "-d", BUILD_DB, "--no-owner",
                "--no-privileges", "--no-comments", "--encoding=UTF8", "--quote-all-identifiers"], capture=True)
    dump = "\n".join(line for line in dump.splitlines()
                     if not line.startswith(("\\restrict", "\\unrestrict", "SET transaction_timeout")))

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    (OUT / "00_create_role_and_database.sql").write_text(ROLE_SQL.format(stamp=stamp), encoding="utf-8")
    header = SCHEMA_HEADER.format(stamp=stamp, slug=args.demo_slug)
    (OUT / "01_pramanix_schema.sql").write_text(header + dump + GRANTS_SQL, encoding="utf-8")
    print("[4/4] done ->", OUT)
    run(psql + ["-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {BUILD_DB} WITH (FORCE)"])


ROLE_SQL = """-- =====================================================================
-- Pramanix tenant install - step 0: role and database      (generated {stamp})
-- Run as a superuser, e.g.:
--   psql -h localhost -p 5432 -U postgres -f 00_create_role_and_database.sql
-- Change the password below before running.
-- =====================================================================
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pmx_app') THEN
    CREATE ROLE pmx_app LOGIN PASSWORD 'CHANGE_ME_pmx_app_password';
  END IF;
END$$;

SELECT 'CREATE DATABASE pmx_tenants OWNER pmx_app ENCODING ''UTF8'' TEMPLATE template0'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pmx_tenants')\\gexec

\\connect pmx_tenants
-- extensions need superuser; the app only uses them
CREATE EXTENSION IF NOT EXISTS citext;
-- pgvector is optional on this version of the schema (embeddings are double precision[]):
-- CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO pmx_app;
ALTER SCHEMA public OWNER TO pmx_app;
"""

SCHEMA_HEADER = """-- =====================================================================
-- Pramanix tenant install - step 1: schema                  (generated {stamp})
--
-- Database pmx_tenants (shared install, django-tenants: one schema per client).
--   public        install-wide tables (tenancy_client, tenancy_domain, candidates, candidate_otps,
--                 candidate_sessions, candidate_invitation_index, report_shares, catalog_*,
--                 control_outbox, internal_jobs, support_sessions, django bookkeeping)
--   t_{slug}        demo client schema with all client tables, org settings and two dev users:
--                 admin@{slug}.test / hr@{slug}.test  password Demo@12345  (DEV ONLY - delete for production)
--
-- Run AFTER 00_create_role_and_database.sql, connected as pmx_app:
--   psql -h localhost -p 5432 -U pmx_app -d pmx_tenants -v ON_ERROR_STOP=1 -f 01_pramanix_schema.sql
-- New clients are NOT created by SQL: the app creates each client schema
-- (python manage.py provision_tenant ... or the Product Admin internal API), which runs the same migrations.
-- =====================================================================

"""

GRANTS_SQL = """

-- ---------------------------------------------------------------------
-- make sure the application role owns everything it needs to migrate later
-- (no-op when this file was run as pmx_app)
-- ---------------------------------------------------------------------
DO $$
DECLARE s text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pmx_app') AND current_user <> 'pmx_app' THEN
    FOR s IN SELECT nspname FROM pg_namespace WHERE nspname = 'public' OR nspname LIKE 't\\_%' LOOP
      EXECUTE format('GRANT ALL ON SCHEMA %I TO pmx_app', s);
      EXECUTE format('GRANT ALL ON ALL TABLES IN SCHEMA %I TO pmx_app', s);
      EXECUTE format('GRANT ALL ON ALL SEQUENCES IN SCHEMA %I TO pmx_app', s);
    END LOOP;
  END IF;
END$$;
"""

if __name__ == "__main__":
    main()
