# pramanix-app architecture

Implements v2 §4–§10 (`docs/source/v2.txt`). Functional behaviour: PRD v3.1 (`docs/source/prd.txt`).

## 1. Hosts and routing

| Host | URLconf | Who | Schema |
|---|---|---|---|
| `<slug>.pramanix.ai` | `pramanix/urls_tenant.py` | Org Admin, HR (and candidates on a dedicated install) | `t_<slug>` + `public` |
| `app.pramanix.ai` | `pramanix/urls_public.py` | Candidates: OTP sign-in, home, runner `/t/<slug>/<token>/` | `public`; runner switches to the client schema |
| `verify.pramanix.ai` | `pramanix/urls_public.py` | Anyone: `/v/<public_id>/` | `public` only (reads `report_shares.snapshot`) |
| install base URL | `/internal/v1/` | Product Admin (HMAC + IP allowlist) | `public`, then the client schema |

`django_tenants.middleware.TenantMainMiddleware` maps the host to `tenancy_domain` → sets
`search_path = t_<slug>, public`. Unknown hosts → 404. `TenantStatusMiddleware` returns 503 for
suspended/closed clients. `SupportReadOnlyMiddleware` blocks writes during PraAmit support sessions.

## 2. Apps

| App | Type | Responsibility |
|---|---|---|
| `core` | — | Base models (uuid, timestamps, citext, CHECK helper), AES-GCM secrets, per-client storage, i18n middleware, email, rate limiting, UI template tags |
| `tenancy` | shared | Client/Domain, provisioning service, support access, CLI commands, closed-schema drop |
| `candidates_global` | shared | Candidate identity, OTP, sessions, cross-client invitation index, account deletion |
| `sharing` | shared | Public report snapshots, verify page, OG image |
| `catalog` | shared | Read-only copies of Control DB skills/aliases/prompts/settings/plans |
| `control_link` | shared | Internal API, HMAC signing, outbox, heartbeat, catalog sync, usage |
| `accounts` | tenant | Staff users (Argon2), lockout, temp passwords, reset links, invites, team screen |
| `org` | tenant | Settings (branding, language, defaults, anti-cheating, proctoring, visibility, retention, AI provider, usage), dashboard, retention job, translation tools |
| `hiring` | tenant | JDs, skills, org candidates, resumes, applications, match score, bulk upload |
| `assessments` | tenant | Question bank, AI paper setup/review/approve, coding problems, proctoring profile, invitations |
| `testing` | tenant | Runner (attempts, answers, coding, proctoring events, sessions, consents), scoring, integrity, results UI, PDF |
| `ai` | tenant | Provider layer (fake/Azure/OpenAI-compatible/Anthropic/Gemini/Ollama), prompts, extraction, generation, Judge0 client, jobs |
| `audit` | tenant | Audit log + UI, tenant outbox (emails) |

Cross-module calls go through the service functions listed in `docs/CONTRACTS.md` §4.

## 3. Key flows

- **Provisioning** (`tenancy.services.create_client`, idempotent by slug): client row → domain → `CREATE SCHEMA` +
  tenant migrations → bucket `pmx-<slug>` → default `org_settings`/`llm_config` → active. Then `create_org_admin`
  returns a one-time temporary password (24 h, forced change).
- **Screening**: JD → `ai.extract_jd` → open → candidates (resume parsed once per org) → application + match score
  (PRD 8.1, computed in code) → assessment setup → `ai.generate_paper` (bank mix + AI + validation) → HR review →
  approve (freeze snapshot, questions enter bank) → `send_invitation` (public candidate + index row + hashed token + email).
- **Test**: candidate OTP → home (index rows across clients) → landing/consent/system check → `start_attempt`
  (frozen order, profile, weights) → answers autosaved; server owns deadline, per-question timers, focus limit,
  single session → `finalize_attempt` (scoring PRD 8.3, integrity PRD 8.4/8.9, HR email) → report/share.
- **Coding**: Run/Submit queued to Celery → `ai.judge0.run_cases` (never executes in the app) → result pushed over
  Channels `ws/attempt/<id>/` with polling fallback → COD-12 points → `recompute_result`.

## 4. Security and isolation

- Tenant from host only; client tables live only in client schemas; cross-tenant tests in every suite.
- Passwords Argon2; OTPs, reset/invite/session/invitation tokens stored as SHA-256 hashes; AI keys, reference
  solutions and copy-link tokens AES-GCM with `PRAMANIX_MASTER_KEY`.
- Staff session carries `auth_version` + role: password/role/status change ends every session on the next request;
  idle timeout; 8 h absolute.
- Proctoring media in the client bucket, signed URLs (≤120 s), every view audited, retention job.
- Internal API: HMAC-SHA256 over method/path/timestamp/body, ±5 min skew, IP allowlist, idempotent job ids.

## 5. Background work

Celery tasks always take `schema_name` first and run in `schema_context`. Beat schedule: `pramanix/celery.py`.
Without `REDIS_URL` tasks run eagerly (development).

## 6. Known gaps / production checklist

- Set real `PRAMANIX_MASTER_KEY`, `DJANGO_SECRET_KEY`, SMTP, AI provider keys, Judge0 URL/token, MinIO keys.
- WeasyPrint needs Pango/GTK (installed in the Docker image); on Windows the PDF falls back to xhtml2pdf
  (no SVG logos or non-Latin scripts in the PDF).
- Embeddings are `double precision[]`; switch to pgvector when the server has it.
- Browser-only parts (camera, screen share, MediaPipe, Monaco, websockets) need a manual browser pass.
