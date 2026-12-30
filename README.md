# pramanix-app — Pramanix tenant application

The product clients and candidates use: Org Admins and HR on `<slug>.pramanix.ai`, candidates on
`app.pramanix.ai`, public report links on `verify.pramanix.ai`. Built per
**Pramanix — Solution Architecture and Database Design v2** (`docs/source/v2.txt`) and the
**Functional PRD v3.1** (`docs/source/prd.txt`).

Stack: Python 3.12 · Django 5.2 · django-tenants (one PostgreSQL schema per client) · HTMX ·
vanilla JS candidate runner (Monaco for coding) · Celery + Redis · Channels · MinIO/S3 · WeasyPrint.

| Doc | What |
|---|---|
| `docs/ARCHITECTURE.md` | How the code is organised, request flow, tenancy, security |
| `docs/DATABASE.md` | Every table, schema by schema |
| `docs/DESIGN_SYSTEM.md` | UI tokens, components, motion — reuse for future products |
| `docs/CONTRACTS.md` | Module ownership and service interfaces |
| `docs/internal-api-v1.yaml` | Product Admin ↔ install API (HMAC signed) |
| `db/sql/` | SQL files the DBA runs (see below) |

## 1. Database setup (DBA)

1. `psql -h <host> -p 5432 -U postgres -f db/sql/00_create_role_and_database.sql` (edit the password first)
2. `psql -h <host> -p 5432 -U pmx_app -d pmx_tenants -v ON_ERROR_STOP=1 -f db/sql/01_pramanix_schema.sql`
3. Put the connection in `.env`: `DB_NAME=pmx_tenants DB_USER=pmx_app DB_PASSWORD=… DB_HOST=… DB_PORT=5432`

The schema file contains the install-wide `public` schema plus a ready `t_demo` client
(admin@demo.test / hr@demo.test, password `Demo@12345`, **development only**). New clients are
created by the application, never by hand-written SQL:

```bash
python manage.py provision_tenant --slug acme --name "Acme Ltd"
python manage.py create_org_admin --slug acme --email hr.head@acme.com --name "Priya Sharma"   # prints the temp password once
```

Regenerate the SQL after model changes: `.venv/Scripts/python.exe db/build_schema_sql.py`
(builds on the private dev cluster, never on port 5432).

## 2. Run locally (Windows)

```powershell
.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

- Staff: http://demo.localhost:8000 (`*.localhost` resolves to 127.0.0.1 in Chrome/Edge/Firefox)
- Candidates: http://localhost:8000/candidate/  ·  Verify page: http://127.0.0.1:8000/v/<id>/
- Emails print to the console (`EMAIL_BACKEND` console) — OTP codes and links appear there.
- AI runs in **fake** mode and Judge0 in **fake** mode until keys are added to `.env`:
  `AI_PROVIDER=azure_openai AI_BASE_URL=… AI_API_KEY=… AI_MODEL_SMALL=… AI_MODEL_LARGE=… AI_MODEL_EMBEDDING=…`,
  `JUDGE0_MODE=judge0 JUDGE0_URL=… JUDGE0_TOKEN=…` (or `JUDGE0_RAPIDAPI_HOST` for Sulu/RapidAPI).
- Celery runs tasks inline (eager) when `REDIS_URL` is empty. With Redis: `celery -A pramanix worker -l info` and `celery -A pramanix beat`.

Private dev database used during development: a separate PostgreSQL 18 cluster in `.devdb/`
on port 5499 (start: `"C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" -D .devdb\data -o "-p 5499" -l .devdb\pg.log start`).

## 3. Tests

```powershell
.venv\Scripts\python.exe -m pytest            # all suites, uses test_pmx_tenants on the dev cluster
.venv\Scripts\python.exe -m pytest tests/accounts --create-db
```

Two test tenants (acme, beta) are provisioned per session; every module has cross-tenant tests.

## 4. Languages

Every language Django knows is selectable. The Org Admin picks the default and enabled languages
(Settings → Language); staff pick theirs in their profile; candidates pick any language in the top bar.
Assessment content is generated in the assessment's language.

```powershell
.venv\Scripts\python.exe manage.py extract_messages --lang hi --lang ta
.venv\Scripts\python.exe manage.py translate_ui --lang ta     # fills missing strings with the AI provider
.venv\Scripts\python.exe manage.py compile_messages
```

## 5. Deploy

`deploy/` has the Dockerfile, docker-compose (web, worker, beat, Redis, MinIO, PostgreSQL 16 + pgvector)
and the Nginx routing from v2 §5. Release order: v2 §10.
