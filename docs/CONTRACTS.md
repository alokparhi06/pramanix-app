# pramanix-app — build contracts

Read this before changing code. It fixes who owns which files, the service interfaces that
modules call across each other, URL names, and coding conventions. Sources of truth for behaviour:
`docs/source/v2.txt` (architecture) and `docs/source/prd.txt` (Functional PRD v3, requirement IDs).

## 1. Stack and run

- Python 3.12, Django 5.2, django-tenants (schema per client), HTMX 2, vanilla JS, Celery (eager in dev), Channels.
- **No React.** Candidate test runner is Django templates + vanilla JS (Monaco from CDN for coding only).
- Python: `.venv/Scripts/python.exe`. Dev DB: private Postgres 18 on port 5499 (trust auth), DB `pmx_tenants`.
- Tests: `.venv/Scripts/python.exe -m pytest tests/<area>` (fixtures in `tests/conftest.py`: `tenant` (acme, schema
  active inside the fixture), `other_tenant` (beta), `admin_user`, `hr_user`, `make_user`, `staff_client(user)`,
  `public_client`, `anon_tenant_client`). First run of a session add `--create-db` if models changed.
- Dev server: `.venv/Scripts/python.exe manage.py runserver` then http://demo.localhost:8000 (admin@demo.test / Demo@12345)
  and http://localhost:8000 (candidate side).

## 2. Hard rules

1. Tenant isolation: tenant models only ever read inside the request's schema or `schema_context(schema)`.
   Public models (`apps.tenancy`, `candidates_global`, `sharing`, `catalog`, `control_link`) are reachable from any schema.
   A tenant table never has a FK to a public table — store the uuid by value (`candidate_id`).
2. Celery tasks that touch tenant data take `schema_name` as first arg and run inside `schema_context`.
   Dispatch with `transaction.on_commit(lambda: task.delay(connection.schema_name, ...))`.
3. Every staff view is decorated with `apps.accounts.permissions.staff_required` or `org_admin_required`.
   HR visibility (ORG-04): use `visible_candidates(user, qs)` / `can_see_candidate(user, oc)`.
4. Every data-changing staff action calls `apps.audit.services.audit(request, "<area>.<verb>", entity, detail)`.
   Never put secrets/OTPs/tokens/passwords in audit detail or logs.
5. **All user-facing strings are translatable**: `{% translate %}` / `{% blocktranslate %}` in templates,
   `gettext`/`gettext_lazy as _` in Python. The UI must work in any language (RTL via `dir` on `<html>`).
   Assessment content language = `Assessment.language`; AI prompts must ask for output in that language.
6. Do **not** edit `pramanix/settings.py`, `pramanix/urls_*.py`, `apps/core/*`, `static/css/pramanix.css`,
   `static/js/app.js`, `templates/base.html`, `templates/layouts/*` — ask (report it) instead. You may add new
   CSS in your own file `static/css/<area>.css` and JS in `static/js/<area>.js` and include them via `{% block head %}` / `{% block scripts %}`.
7. Models: change only models in apps you own (table below); then run `manage.py makemigrations <your_app>` only.
   Never edit another app's models or migrations; report what you need.
8. Templates live in `templates/<app>/...`. Staff pages extend `layouts/staff.html` (block `content`);
   candidate pages extend `layouts/candidate.html`; sign-in style pages extend `layouts/auth.html` (block `panel`).
   Use the design system classes (docs/DESIGN_SYSTEM.md, read `static/css/pramanix.css`) — cards, `.table`,
   `{% badge status %}`, `{% icon 'name' %}` (ids in `templates/components/icons.html`), `{% score_ring value %}`,
   `components/field.html` for form fields, `.stagger` for list entrance animation, `.page-head`, `.empty`.
9. Payload limits and validations from PRD 8.7 must be enforced server-side.
10. Write pytest tests for your services and views in `tests/<area>/`, including a cross-tenant test where relevant.

## 3. Ownership

| Area / agent | Owns (may create/modify) |
|---|---|
| platform | `apps/tenancy/*` (except models/services core logic may be extended), `apps/control_link/*`, `apps/catalog/*` (sync + seed data), management commands in `apps/tenancy/management/`, `deploy/` (Dockerfile, compose, nginx), `tests/platform/` |
| org | `apps/org/*` (settings screens, AI provider screen, usage, dashboard `views_dashboard.py`, retention task), `apps/audit/*` (list UI, tenant outbox task), i18n tools `apps/org/management/commands/` (`extract_messages`, `translate_ui`, `compile_messages`), `locale/`, `templates/org/`, `templates/audit/`, `tests/org/` |
| ai | `apps/ai/*` (provider layer, prompts, services, Judge0 client, jobs, `apps/ai/urls.py` job status), `apps/core/textextract.py` is NOT core-owned: create `apps/ai/textextract.py`, catalog default skills loader `apps/ai/management/commands/load_default_catalog.py`, `tests/ai/` |
| hiring | `apps/hiring/*`, `templates/hiring/`, `tests/hiring/` |
| assessments | `apps/assessments/*` (setup, generation screens, review, coding review, proctoring profile, bank, send + invitations service, reminders/expiry tasks), `templates/assessments/`, `tests/assessments/` |
| candidate | `apps/candidates_global/*`, `apps/sharing/*`, candidate runner in `apps/testing/` (`urls_candidate.py`, `views_candidate.py`, `services/runner.py`, `services/proctoring.py`, `consumers.py`, `routing.py`, `tasks.py` auto-submit), `static/js/runner*.js`, `templates/candidate/`, `templates/runner/`, `templates/sharing/`, `tests/candidate/`. Owns `apps/testing/models.py` changes. |
| results | `apps/testing/services/scoring.py`, `apps/testing/services/integrity.py`, `apps/testing/services/reports.py` (PDF), `apps/testing/urls_staff.py`, `apps/testing/views_staff.py`, `templates/results/`, `tests/results/` |

## 4. Cross-module service interfaces (implement exactly these names)

### apps.ai (owner: ai)
```python
# apps/ai/provider.py
class AiError(Exception): ...
def complete_json(feature: str, variables: dict, *, tier: str = "nano", language: str = "en",
                  related=None, user=None) -> dict
    # uses prompt template for `feature` (catalog_prompts active version, else built-in default in apps/ai/prompts.py),
    # org LlmConfig (custom provider, fallback to platform) or install default (settings.AI_*); validates JSON;
    # logs LlmCall; raises AiError after retries. AI_PROVIDER=fake returns deterministic realistic data per feature.
def embed(texts: list[str], *, related=None) -> list[list[float]]
def cosine(a: list[float] | None, b: list[float] | None) -> float
def test_connection(cfg: "LlmConfig", api_key: str | None = None) -> tuple[bool, str]

# apps/ai/textextract.py
class ExtractError(Exception): ...           # message is user-facing (translated)
def extract_text(filename: str, data: bytes) -> str   # PDF (pypdf), DOCX (python-docx), TXT; rejects image-only PDFs, >5 MB

# apps/ai/skills.py
def canonical_skill(name: str) -> tuple[str, uuid.UUID | None]   # via catalog_skills/aliases; unknown -> queue alias_pending
def skill_suggestions(prefix: str, limit: int = 10) -> list[str]

# apps/ai/services.py  (all run inside the current tenant schema)
def extract_jd(jd: JobDescription) -> None          # JD-02: fills jd.skills (core/nice, weight, expected_years), seniority, embedding
def parse_resume(oc: OrgCandidate) -> None          # CAN-03: fills parsed, skills (source=ai), experience, title, embedding
def compute_match(app: Application) -> None         # CAN-04 / PRD 8.1 five-part score, computed in code; sets match_score, match_breakdown
                                                    #   breakdown = {"parts": {core, nice, experience, depth, semantic}, "matched": [], "partial": [], "missing": []}
def generate_paper(assessment: Assessment, job: AiJob | None = None) -> None
    # AIG-03/04/07: bank mix + AI drafts, validation, near-duplicate check, retries x3; creates draft Questions +
    # QuestionMcq + AssessmentQuestion; coding items via generate_coding_question; sets status REVIEW; progress on job.
def regenerate_item(item: AssessmentQuestion) -> AssessmentQuestion
def generate_coding_question(assessment, skill: str, difficulty: str) -> Question   # COD-04, then verify_coding
def verify_coding(question: Question) -> bool      # COD-05: run reference in Judge0 on all cases; sets verification_status
def validate_mcq(data: dict) -> list[str]          # AIG-04 issue codes, [] when valid

# apps/ai/jobs.py
def start_job(kind: str, target, params: dict | None = None, user=None) -> AiJob   # creates AiJob + dispatches Celery on commit
# Celery: apps/ai/tasks.py  run_job(schema_name, job_id)
# URL: ai:job_status (GET /ai/jobs/<uuid>/) -> HTMX partial with progress; sends HX-Refresh / HX-Redirect when done (job.result.get("redirect"))

# apps/ai/judge0.py
@dataclass CaseResult(case_id, passed: bool, status: str, stdout: str, time_ms: int|None, memory_kb: int|None, compile_output: str)
def run_cases(language: str, source: str, cases: list[ProblemTestCase], time_limit_ms: int, memory_mb: int) -> list[CaseResult]
    # JUDGE0_MODE=fake: deterministic local simulation WITHOUT executing code: passes when source contains no "FAIL" marker
    # and is non-empty; compile_error when source contains "COMPILE_ERROR". Real mode: batch submissions + polling.
    # Output compare: trim trailing whitespace per line, normalise line endings (PRD 8.8).
```

### apps.assessments (owner: assessments)
```python
# apps/assessments/invitations.py
def send_invitation(assessment, org_candidate, *, sent_by, validity_hours: int, message: str = "",
                    application=None, send_email: bool = True) -> tuple[Invitation, str]   # returns (invitation, candidate link)
    # creates/gets public Candidate by email, sets OrgCandidate.candidate_id, freezes proctoring profile,
    # writes candidate_invitation_index via sync_index, updates application status -> assessment_sent, emails candidate.
def reissue(invitation, *, reason: str, by) -> tuple[Invitation, str]      # INV-03; supersedes, auto-submits open attempt (reason superseded)
def sync_index(invitation) -> None    # upsert public CandidateInvitationIndex for this invitation (status, times, report flags)
def candidate_link(invitation, raw_token: str) -> str   # candidate_url(f"/t/{slug}/{raw_token}/")
def find_by_token(raw_token: str) -> Invitation | None  # in current schema, by token_hash
```

### apps.testing (owners: candidate = runner, results = scoring)
```python
# apps/testing/services/scoring.py  (owner: results)
def finalize_attempt(attempt: Attempt, reason: str) -> Result
    # idempotent: marks attempt submitted (status, submitted_at, submit_reason), auto-submits coding drafts (via runner hook
    # apps.testing.services.runner.flush_coding_drafts(attempt)), grades MCQs (PRD 8.3 incl. negative marking), computes
    # Result (sections, skills, band, pass, integrity), updates invitation/application status, question stats, sync_index,
    # notifies HR owner by email. Coding not yet graded -> Result.coding_pending=True; recompute_result() later.
def recompute_result(attempt: Attempt) -> Result
def band_for(pct: float) -> str
# apps/testing/services/integrity.py (owner: results)
def integrity_for(attempt) -> tuple[int, str, dict]   # score 0..100, label, flags per type (30-second dedupe rule, PRD 8.4/8.9)

# apps/testing/services/runner.py (owner: candidate)
def flush_coding_drafts(attempt) -> None             # submit latest cached draft for unsubmitted coding questions
def record_event(attempt, type: str, *, layer: int, question_seq=None, detail=None, snapshot_path="", client_ts=None) -> ProctoringEvent
```

## 5. URL names (staff layout links to these — must exist)

`dashboard`, `accounts:*` (done), `org:settings`, `org:logo` (serves org logo), `hiring:jd_list`, `hiring:candidate_list`
(supports `?q=`), `assessments:list`, `assessments:bank`, `results:list`, `audit:list`,
`candidate:login`, `candidate:home`, `candidate:logout`, `candidate:account`, `runner:landing` (`/t/<slug>/<token>/`),
`sharing:verify` (`/v/<public_id>/`), `ai:job_status`, `support:enter`, `internal:*`.

## 6. Domain model quick reference
See `apps/*/models.py` — they are the schema of record and are documented inline.
Status lifecycles: PRD 8.6. Scoring: PRD 8.3. Integrity: PRD 8.4 + 8.9. Limits: PRD 8.7. Coding: PRD 8.8.
