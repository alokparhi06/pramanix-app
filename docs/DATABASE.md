# Pramanix database (generated from models — do not edit by hand)

Regenerate: `.venv/Scripts/python.exe db/build_database_doc.py`. SQL files: `db/sql/`.

Database `pmx_tenants` (shared install). Schema `public` holds install-wide data; every client gets a
schema `t_<slug>` with the same client tables. A dedicated install has the same layout in its own database.
Client tables never reference another schema: `candidate_id` points to `public.candidates` **by value**.
Conventions: uuid PKs (`gen_random_uuid()`), `timestamptz` UTC, `created_at`/`updated_at`, enums as CHECK constraints,
emails as `citext`, embeddings as `double precision[]` (switch to pgvector later).

## public schema (one copy per install)

### `tenancy_client`

One row per client schema in this install (plus the 'public' row). Mirrors the Control DB tenant.

| Column | Type | Null | Notes |
|---|---|---|---|
| `schema_name` | varchar(63) |  | unique |
| `id` | uuid |  | PK |
| `control_tenant_id` | uuid | yes | unique |
| `slug` | varchar(63) |  | unique |
| `name` | varchar(200) |  |  |
| `status` | varchar(20) |  | one of: provisioning, active, suspended, closed, failed |
| `plan_code` | varchar(50) |  |  |
| `limits` | jsonb |  |  |
| `storage_bucket` | varchar(63) |  |  |
| `schema_version` | varchar(50) |  |  |
| `created_on` | timestamptz |  |  |
| `activated_at` | timestamptz | yes |  |
| `suspended_at` | timestamptz | yes |  |
| `closed_at` | timestamptz | yes |  |
| `drop_after` | timestamptz | yes |  |
| `updated_at` | timestamptz |  |  |

Constraints: `tenancy_client_status_chk`

### `tenancy_domain`

| Column | Type | Null | Notes |
|---|---|---|---|
| `domain` | varchar(253) |  | unique |
| `tenant_id` | uuid |  | FK → `tenancy_client` |
| `is_primary` | boolean |  |  |
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |

### `internal_jobs`

Idempotency record for every internal API call from the Product Admin (by job id).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `job_id` | varchar(100) |  | unique |
| `action` | varchar(50) |  |  |
| `slug` | varchar(63) |  |  |
| `status` | varchar(20) |  |  |
| `request` | jsonb |  |  |
| `response` | jsonb |  |  |
| `error` | text |  |  |
| `finished_at` | timestamptz | yes |  |

Constraints: `internal_jobs_status_chk`

### `support_sessions`

Time-boxed, read-only support access opened by the Product Admin (approved and audited there).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `client_id` | uuid |  | FK → `tenancy_client` |
| `control_request_id` | uuid | yes |  |
| `admin_email` | varchar(254) |  |  |
| `reason` | text |  |  |
| `token_hash` | varchar(64) |  | unique |
| `starts_at` | timestamptz |  |  |
| `ends_at` | timestamptz |  |  |
| `revoked_at` | timestamptz | yes |  |
| `last_used_at` | timestamptz | yes |  |

### `candidates`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `email` | citext |  | unique |
| `name` | varchar(200) |  |  |
| `phone` | varchar(40) |  |  |
| `status` | varchar(20) |  | one of: active, deletion_requested, deleted |
| `preferred_language` | varchar(15) |  |  |
| `last_login_at` | timestamptz | yes |  |
| `deletion_requested_at` | timestamptz | yes |  |
| `deleted_at` | timestamptz | yes |  |

Constraints: `candidates_status_chk`

### `candidate_otps`

6-digit code, hashed; 10-minute validity; 5 wrong codes lock for 15 minutes (ACC-07).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `email` | citext |  |  |
| `code_hash` | varchar(64) |  |  |
| `expires_at` | timestamptz |  |  |
| `attempts` | smallint |  |  |
| `locked_until` | timestamptz | yes |  |
| `consumed_at` | timestamptz | yes |  |
| `request_ip` | inet | yes |  |

### `candidate_sessions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `candidate_id` | uuid |  | FK → `candidates` |
| `refresh_token_hash` | varchar(64) |  | unique |
| `ip` | inet | yes |  |
| `user_agent` | varchar(400) |  |  |
| `expires_at` | timestamptz |  |  |
| `revoked_at` | timestamptz | yes |  |
| `last_seen_at` | timestamptz | yes |  |

### `candidate_invitation_index`

Candidate home across clients of this install. Written by the client schema when an invitation changes.  invitation_id points to <client schema>.invitations.id by value (no cross-schema FK).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `candidate_id` | uuid |  | FK → `candidates` |
| `client_id` | uuid |  | FK → `tenancy_client` |
| `invitation_id` | uuid |  |  |
| `org_name` | varchar(200) |  |  |
| `assessment_title` | varchar(300) |  |  |
| `role_title` | varchar(300) |  |  |
| `duration_min` | integer |  |  |
| `question_count` | integer |  |  |
| `status` | varchar(20) |  | one of: pending, in_progress, submitted, expired, superseded |
| `expires_at` | timestamptz |  |  |
| `started_at` | timestamptz | yes |  |
| `submitted_at` | timestamptz | yes |  |
| `report_allowed` | boolean |  |  |
| `report_mode` | varchar(20) |  |  |

Constraints: `cii_client_invitation_uniq`, `cii_status_chk`

### `report_shares`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `public_id` | varchar(24) |  | unique |
| `candidate_id` | uuid |  | FK → `candidates` |
| `client_id` | uuid |  | FK → `tenancy_client` |
| `invitation_id` | uuid |  |  |
| `verification_id` | varchar(24) |  |  |
| `snapshot` | jsonb |  |  |
| `og_image_key` | varchar(300) |  |  |
| `enabled` | boolean |  |  |
| `view_count` | integer |  |  |
| `revoked_at` | timestamptz | yes |  |
| `revoked_reason` | varchar(40) |  |  |

Constraints: `report_shares_client_inv_uniq`

### `catalog_skills`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `name` | citext |  | unique |
| `category` | varchar(100) |  |  |
| `is_active` | boolean |  |  |
| `catalog_version` | integer |  |  |

### `catalog_skill_aliases`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `skill_id` | uuid | yes | FK → `catalog_skills` |
| `alias` | citext |  | unique |
| `status` | varchar(20) |  |  |
| `catalog_version` | integer |  |  |

Constraints: `catalog_skill_aliases_status_chk`

### `catalog_prompts`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `feature` | varchar(60) |  |  |
| `version` | integer |  |  |
| `system_prompt` | text |  |  |
| `user_template` | text |  |  |
| `json_schema` | jsonb |  |  |
| `model_tier` | varchar(10) |  |  |
| `is_active` | boolean |  |  |
| `catalog_version` | integer |  |  |

Constraints: `catalog_prompts_feature_version_uniq`, `catalog_prompts_tier_chk`

### `catalog_settings`

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `key` | varchar(100) |  | PK |
| `value` | jsonb |  |  |
| `version` | integer |  |  |

### `catalog_plans`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `code` | varchar(50) |  | unique |
| `name` | varchar(100) |  |  |
| `hr_seats` | integer | yes |  |
| `assessments_per_month` | integer | yes |  |
| `ai_tokens_per_month` | bigint | yes |  |
| `coding_enabled` | boolean |  |  |
| `proctoring_layers_allowed` | jsonb |  |  |
| `is_active` | boolean |  |  |
| `catalog_version` | integer |  |  |

### `catalog_versions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `kind` | varchar(20) |  | PK |
| `version` | integer |  |  |
| `synced_at` | timestamptz | yes |  |

### `control_outbox`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `event_id` | uuid |  | unique |
| `type` | varchar(20) |  | one of: usage, heartbeat, alias_pending, tenant_status |
| `payload` | jsonb |  |  |
| `sent_at` | timestamptz | yes |  |
| `attempts` | integer |  |  |
| `last_error` | text |  |  |

Constraints: `control_outbox_type_chk`

## client schema (one per client, e.g. t_acme)

### `users`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `email` | citext |  | unique |
| `name` | varchar(200) |  |  |
| `role` | varchar(20) |  | one of: org_admin, hr |
| `status` | varchar(20) |  | one of: invited, active, deactivated |
| `password_hash` | varchar(255) |  |  |
| `last_login_at` | timestamptz | yes |  |
| `failed_logins` | smallint |  |  |
| `locked_until` | timestamptz | yes |  |
| `must_change_password` | boolean |  |  |
| `temp_password_expires_at` | timestamptz | yes |  |
| `password_changed_at` | timestamptz | yes |  |
| `auth_version` | integer |  |  |
| `preferred_language` | varchar(15) |  |  |
| `title` | varchar(120) |  |  |
| `totp_secret_enc` | text |  |  |
| `totp_enabled` | boolean |  |  |
| `invited_at` | timestamptz | yes |  |
| `deactivated_at` | timestamptz | yes |  |
| `created_by_id` | uuid | yes | FK → `users` |

Constraints: `users_role_chk`, `users_status_chk`

### `user_invites`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `email` | citext |  |  |
| `name` | varchar(200) |  |  |
| `role` | varchar(20) |  | one of: org_admin, hr |
| `token_hash` | varchar(64) |  | unique |
| `invited_by_id` | uuid | yes | FK → `users` |
| `expires_at` | timestamptz |  |  |
| `accepted_at` | timestamptz | yes |  |
| `revoked_at` | timestamptz | yes |  |

Constraints: `user_invites_role_chk`, `user_invites_open_email_uniq`

### `password_resets`

One-time reset link, hashed at rest, 30 minutes (ACC-05).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `user_id` | uuid |  | FK → `users` |
| `token_hash` | varchar(64) |  | unique |
| `expires_at` | timestamptz |  |  |
| `used_at` | timestamptz | yes |  |
| `requested_ip` | inet | yes |  |

### `org_settings`

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `id` | smallint |  | PK |
| `display_name` | varchar(200) |  |  |
| `logo_path` | varchar(300) |  |  |
| `brand_color` | varchar(7) |  |  |
| `report_footer` | varchar(500) |  |  |
| `hr_contact_email` | varchar(254) |  |  |
| `default_language` | varchar(15) |  |  |
| `enabled_languages` | jsonb |  |  |
| `timezone` | varchar(60) |  |  |
| `default_duration_min` | smallint |  |  |
| `default_pass_threshold` | smallint |  |  |
| `bank_mix_pct` | smallint |  |  |
| `negative_marking` | boolean |  |  |
| `default_link_validity_hours` | smallint |  |  |
| `max_focus_events` | smallint |  |  |
| `integrity_weights` | jsonb |  |  |
| `proctoring_defaults` | jsonb |  |  |
| `proctoring_retention_days` | smallint |  |  |
| `hr_sees_all_candidates` | boolean |  |  |
| `report_mode` | varchar(20) |  | one of: off, band, score_band |
| `retention_days` | smallint |  |  |

Constraints: `org_settings_singleton_chk`, `org_settings_report_mode_chk`, `org_settings_focus_chk`, `org_settings_retention_chk`, `org_settings_media_retention_chk`

### `llm_config`

mode=platform uses the install default (catalog/env); mode=custom uses the org's own provider (LLM-02).

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `id` | smallint |  | PK |
| `mode` | varchar(20) |  |  |
| `provider` | varchar(30) |  | one of: azure_openai, openai_compatible, anthropic, gemini, ollama |
| `base_url` | varchar(300) |  |  |
| `api_version` | varchar(40) |  |  |
| `api_key_enc` | text |  |  |
| `model_small` | varchar(100) |  |  |
| `model_large` | varchar(100) |  |  |
| `model_embedding` | varchar(100) |  |  |
| `fallback_to_platform` | boolean |  |  |
| `last_tested_at` | timestamptz | yes |  |
| `last_test_ok` | boolean | yes |  |
| `last_test_message` | varchar(500) |  |  |

Constraints: `llm_config_singleton_chk`, `llm_config_mode_chk`

### `job_descriptions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `title` | varchar(200) |  |  |
| `department` | varchar(120) |  |  |
| `location` | varchar(120) |  |  |
| `employment_type` | varchar(20) |  | one of: full_time, part_time, contract, internship |
| `experience_min` | numeric(4, 1) |  |  |
| `experience_max` | numeric(4, 1) |  |  |
| `description_text` | text |  |  |
| `source_file_path` | varchar(300) |  |  |
| `seniority` | varchar(10) |  | one of: junior, mid, senior |
| `status` | varchar(10) |  | one of: draft, open, closed |
| `extraction_status` | varchar(20) |  |  |
| `embedding` | double precision[] | yes |  |
| `owner_id` | uuid |  | FK → `users` |
| `opened_at` | timestamptz | yes |  |
| `closed_at` | timestamptz | yes |  |

Constraints: `job_descriptions_status_chk`, `job_descriptions_emp_type_chk`, `job_descriptions_exp_range_chk`

### `jd_skills`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `jd_id` | uuid |  | FK → `job_descriptions` |
| `skill_name` | citext |  |  |
| `catalog_skill_id` | uuid | yes |  |
| `importance` | varchar(10) |  | one of: core, nice |
| `weight` | numeric(4, 2) |  |  |
| `expected_years` | numeric(4, 1) | yes |  |

Constraints: `jd_skills_jd_skill_uniq`, `jd_skills_importance_chk`

### `org_candidates`

The candidate as known inside this organisation; one per person (CAN-02).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `candidate_id` | uuid | yes |  |
| `email` | citext |  | unique |
| `name` | varchar(200) |  |  |
| `phone` | varchar(40) |  |  |
| `location` | varchar(120) |  |  |
| `current_title` | varchar(200) |  |  |
| `total_experience_years` | numeric(4, 1) | yes |  |
| `resume_path` | varchar(300) |  |  |
| `resume_filename` | varchar(255) |  |  |
| `resume_text` | text |  |  |
| `resume_sha256` | varchar(64) |  |  |
| `parsed` | jsonb |  |  |
| `parse_status` | varchar(10) |  | one of: none, pending, parsed, failed |
| `parse_error` | varchar(500) |  |  |
| `embedding` | double precision[] | yes |  |
| `owner_id` | uuid |  | FK → `users` |
| `notes` | text |  |  |
| `anonymised_at` | timestamptz | yes |  |

Constraints: `org_candidates_parse_status_chk`

### `candidate_skills`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `org_candidate_id` | uuid |  | FK → `org_candidates` |
| `skill_name` | citext |  |  |
| `catalog_skill_id` | uuid | yes |  |
| `years` | numeric(4, 1) | yes |  |
| `source` | varchar(5) |  | one of: ai, hr |

Constraints: `candidate_skills_uniq`, `candidate_skills_source_chk`

### `applications`

An org candidate considered for one JD; holds the match score and pipeline status (CAN-04, CAN-07).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `jd_id` | uuid |  | FK → `job_descriptions` |
| `org_candidate_id` | uuid |  | FK → `org_candidates` |
| `status` | varchar(20) |  | one of: added, scanned, assessment_sent, in_progress, submitted, shortlisted, rejected |
| `match_score` | smallint | yes |  |
| `match_breakdown` | jsonb |  |  |
| `status_note` | varchar(500) |  |  |
| `status_changed_at` | timestamptz | yes |  |
| `owner_id` | uuid |  | FK → `users` |

Constraints: `applications_jd_candidate_uniq`, `applications_status_chk`, `applications_match_score_chk`

### `questions`

A question. Drafts belong to one paper under review; approval adds it to the org bank (AIG-07).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `type` | varchar(20) |  | one of: mcq_single, mcq_multi, true_false, coding |
| `title` | varchar(300) |  |  |
| `text` | text |  |  |
| `skill_name` | citext |  |  |
| `catalog_skill_id` | uuid | yes |  |
| `difficulty` | varchar(10) |  | one of: easy, medium, hard |
| `explanation` | text |  |  |
| `default_points` | numeric(5, 2) |  |  |
| `source` | varchar(10) |  | one of: ai, bank, manual |
| `status` | varchar(10) |  | one of: draft, approved, retired |
| `language` | varchar(15) |  |  |
| `content_hash` | varchar(64) |  |  |
| `embedding` | double precision[] | yes |  |
| `times_served` | integer |  |  |
| `times_correct` | integer |  |  |
| `origin_question_id` | uuid | yes | FK → `questions` |
| `created_by_id` | uuid | yes | FK → `users` |
| `approved_at` | timestamptz | yes |  |
| `retired_at` | timestamptz | yes |  |

Constraints: `questions_type_chk`, `questions_difficulty_chk`, `questions_source_chk`, `questions_status_chk`

### `question_mcq`

One option of a choice question (mcq_single, mcq_multi, true_false).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `question_id` | uuid |  | FK → `questions` |
| `position` | smallint |  |  |
| `text` | text |  |  |
| `is_correct` | boolean |  |  |

Constraints: `question_mcq_pos_uniq`

### `coding_problems`

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `question_id` | uuid |  | PK; FK → `questions` |
| `input_format` | text |  |  |
| `output_format` | text |  |  |
| `constraints` | text |  |  |
| `examples` | jsonb |  |  |
| `time_limit_ms` | integer |  |  |
| `memory_mb` | integer |  |  |
| `allowed_languages` | jsonb |  |  |
| `reference_language` | varchar(20) |  | one of: csharp, java, python, javascript |
| `reference_solution_enc` | text |  |  |
| `verification_status` | varchar(20) |  | one of: pending, passed, failed, needs_fix |
| `verification_attempts` | smallint |  |  |
| `verified_at` | timestamptz | yes |  |
| `verification_detail` | jsonb |  |  |

Constraints: `coding_problems_verif_chk`, `coding_problems_time_chk`, `coding_problems_mem_chk`

### `problem_starter_codes`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `question_id` | uuid |  | FK → `questions` |
| `language` | varchar(20) |  | one of: csharp, java, python, javascript |
| `code` | text |  |  |

Constraints: `problem_starter_codes_uniq`, `problem_starter_codes_lang_chk`

### `problem_test_cases`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `question_id` | uuid |  | FK → `questions` |
| `visibility` | varchar(10) |  |  |
| `input` | text |  |  |
| `expected_output` | text |  |  |
| `weight` | numeric(5, 2) |  |  |
| `sequence` | smallint |  |  |
| `explanation` | text |  |  |

Constraints: `problem_test_cases_vis_chk`

### `assessments`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `title` | varchar(300) |  |  |
| `purpose` | varchar(20) |  | one of: jd_based, skill_based, template |
| `status` | varchar(20) |  | one of: draft, generating, review, approved, archived |
| `jd_id` | uuid | yes | FK → `job_descriptions` |
| `application_id` | uuid | yes | FK → `applications` |
| `org_candidate_id` | uuid | yes | FK → `org_candidates` |
| `template_id` | uuid | yes | FK → `assessments` |
| `language` | varchar(15) |  |  |
| `skills` | jsonb |  |  |
| `difficulty_profile` | varchar(10) |  | one of: junior, mid, senior, custom |
| `difficulty_mix` | jsonb |  |  |
| `question_count` | smallint |  |  |
| `coding_count` | smallint |  |  |
| `duration_min` | smallint |  |  |
| `pass_threshold` | smallint |  |  |
| `negative_marking` | boolean |  |  |
| `bank_mix_pct` | smallint |  |  |
| `ai_instruction` | text |  |  |
| `generation_progress` | smallint |  |  |
| `generation_error` | text |  |  |
| `created_by_id` | uuid |  | FK → `users` |
| `approved_by_id` | uuid | yes | FK → `users` |
| `approved_at` | timestamptz | yes |  |

Constraints: `assessments_purpose_chk`, `assessments_status_chk`, `assessments_profile_chk`, `assessments_duration_chk`, `assessments_pass_chk`

### `assessment_questions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `assessment_id` | uuid |  | FK → `assessments` |
| `question_id` | uuid |  | FK → `questions` |
| `section` | varchar(10) |  | one of: mcq, coding |
| `sequence` | smallint |  |  |
| `points` | numeric(5, 2) |  |  |
| `time_limit_sec` | integer | yes |  |
| `source` | varchar(10) |  | one of: ai, bank, manual |
| `snapshot` | jsonb |  |  |
| `validation_issues` | jsonb |  |  |

Constraints: `assessment_questions_uniq`, `assessment_questions_section_chk`

### `assessment_proctoring`

Per-assessment proctoring profile, pre-filled from org defaults and frozen when sent (PRC-01).

| Column | Type | Null | Notes |
|---|---|---|---|
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `assessment_id` | uuid |  | PK; FK → `assessments` |
| `layer1_enabled` | boolean |  |  |
| `max_focus_events` | smallint |  |  |
| `block_copy_paste` | boolean |  |  |
| `detect_second_monitor` | boolean |  |  |
| `layer2_enabled` | boolean |  |  |
| `snapshot_interval_sec` | smallint |  |  |
| `face_detection` | boolean |  |  |
| `mic_check` | boolean |  |  |
| `layer3_enabled` | boolean |  |  |
| `layer4_enabled` | boolean |  |  |
| `shuffle` | boolean |  |  |
| `per_question_timer` | boolean |  |  |
| `no_back_navigation` | boolean |  |  |
| `frozen_at` | timestamptz | yes |  |

### `invitations`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `assessment_id` | uuid |  | FK → `assessments` |
| `org_candidate_id` | uuid |  | FK → `org_candidates` |
| `application_id` | uuid | yes | FK → `applications` |
| `candidate_id` | uuid |  |  |
| `token_hash` | varchar(64) |  | unique |
| `token_enc` | text |  |  |
| `status` | varchar(20) |  | one of: pending, in_progress, submitted, expired, superseded |
| `expires_at` | timestamptz |  |  |
| `message` | text |  |  |
| `sent_by_id` | uuid |  | FK → `users` |
| `sent_at` | timestamptz | yes |  |
| `email_sent` | boolean |  |  |
| `reminder_sent_at` | timestamptz | yes |  |
| `superseded_by_id` | uuid | yes | FK → `invitations` |
| `reissue_of_id` | uuid | yes | FK → `invitations` |
| `reissue_reason` | varchar(500) |  |  |
| `consent_declined_at` | timestamptz | yes |  |

Constraints: `invitations_status_chk`

### `attempts`

One sitting of one invitation; the server owns the deadline (TST-03, TST-06).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `invitation_id` | uuid |  | FK → `invitations`; unique |
| `assessment_id` | uuid |  | FK → `assessments` |
| `candidate_id` | uuid |  |  |
| `status` | varchar(20) |  | one of: in_progress, submitted |
| `started_at` | timestamptz |  |  |
| `deadline_at` | timestamptz |  |  |
| `submitted_at` | timestamptz | yes |  |
| `submit_reason` | varchar(20) |  | one of: manual, timeout, focus_limit, superseded |
| `question_order` | jsonb |  |  |
| `option_orders` | jsonb |  |  |
| `current_seq` | smallint |  |  |
| `focus_events` | smallint |  |  |
| `active_session_key` | varchar(64) |  |  |
| `reference_photo_path` | varchar(300) |  |  |
| `proctoring_status` | varchar(10) |  | one of: none, active, paused |
| `paused_reason` | varchar(40) |  |  |
| `start_ip` | inet | yes |  |
| `last_ip` | inet | yes |  |
| `proctoring` | jsonb |  |  |
| `media_deleted_at` | timestamptz | yes |  |

Constraints: `attempts_status_chk`, `attempts_submit_reason_chk`, `attempts_proctoring_status_chk`

### `attempt_questions`

Server enforcement of order, per-question timers and no going back (PRC-08..10).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `attempt_id` | uuid |  | FK → `attempts` |
| `question_id` | uuid |  | FK → `questions` |
| `assessment_question_id` | uuid |  | FK → `assessment_questions` |
| `sequence` | smallint |  |  |
| `served_at` | timestamptz | yes |  |
| `deadline_at` | timestamptz | yes |  |
| `answered_at` | timestamptz | yes |  |
| `marked_for_review` | boolean |  |  |
| `locked` | boolean |  |  |

Constraints: `attempt_questions_uniq`, `attempt_questions_seq_uniq`

### `attempt_sessions`

Every device/browser session; one active at a time (ACH-04, PRC-06).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `attempt_id` | uuid |  | FK → `attempts` |
| `session_key` | varchar(64) |  |  |
| `ip` | inet | yes |  |
| `user_agent` | varchar(400) |  |  |
| `device_fingerprint` | varchar(128) |  |  |
| `screen_count` | smallint | yes |  |
| `started_at` | timestamptz |  |  |
| `last_seen_at` | timestamptz | yes |  |
| `ended_at` | timestamptz | yes |  |
| `end_reason` | varchar(40) |  |  |

### `consents`

Proof of informed consent per invitation (TST-02, PRC-21).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `invitation_id` | uuid |  | FK → `invitations` |
| `attempt_id` | uuid | yes | FK → `attempts` |
| `candidate_id` | uuid |  |  |
| `scopes` | jsonb |  |  |
| `text_version` | varchar(20) |  |  |
| `language` | varchar(15) |  |  |
| `retention_days_shown` | smallint | yes |  |
| `accepted_at` | timestamptz | yes |  |
| `declined_at` | timestamptz | yes |  |
| `ip` | inet | yes |  |
| `user_agent` | varchar(400) |  |  |

### `answers`

Choice answers (selected option ids). Saved on every change (TST-05).

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `attempt_id` | uuid |  | FK → `attempts` |
| `question_id` | uuid |  | FK → `questions` |
| `selected` | jsonb |  |  |
| `is_correct` | boolean | yes |  |
| `points_awarded` | numeric(6, 2) | yes |  |
| `time_spent_ms` | integer |  |  |
| `change_count` | smallint |  |  |
| `first_answered_at` | timestamptz | yes |  |
| `answered_at` | timestamptz | yes |  |

Constraints: `answers_attempt_question_uniq`

### `coding_submissions`

The final Submit per coding question per attempt (Runs are never stored) — COD-09, COD-13.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `attempt_id` | uuid |  | FK → `attempts` |
| `question_id` | uuid |  | FK → `questions` |
| `language` | varchar(20) |  |  |
| `source_code` | text |  |  |
| `status` | varchar(20) |  | one of: queued, running, graded, error, pending_regrade |
| `submit_count` | smallint |  |  |
| `passed_weight` | numeric(7, 2) |  |  |
| `total_weight` | numeric(7, 2) |  |  |
| `passed_cases` | smallint |  |  |
| `total_cases` | smallint |  |  |
| `points_earned` | numeric(6, 2) |  |  |
| `compile_output` | text |  |  |
| `judge0_batch_id` | varchar(200) |  |  |
| `auto_submitted` | boolean |  |  |
| `grade_attempts` | smallint |  |  |
| `submitted_at` | timestamptz |  |  |
| `graded_at` | timestamptz | yes |  |

Constraints: `coding_submissions_uniq`, `coding_submissions_status_chk`

### `submission_test_results`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `submission_id` | uuid |  | FK → `coding_submissions` |
| `test_case_id` | uuid |  | FK → `problem_test_cases` |
| `passed` | boolean |  |  |
| `status` | varchar(20) |  | one of: accepted, wrong_answer, time_limit, memory_limit, runtime_error, compile_error |
| `time_ms` | integer | yes |  |
| `memory_kb` | integer | yes |  |
| `stdout` | text |  |  |

Constraints: `submission_test_results_uniq`, `submission_test_results_status_chk`

### `proctoring_events`

Every monitoring event and periodic snapshot (PRD 8.9). 'counted' marks events used in the score.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | bigint |  | PK |
| `attempt_id` | uuid |  | FK → `attempts` |
| `layer` | smallint |  |  |
| `type` | varchar(40) |  |  |
| `severity` | varchar(10) |  | one of: info, low, medium, high |
| `question_seq` | smallint | yes |  |
| `detail` | jsonb |  |  |
| `snapshot_path` | varchar(300) |  |  |
| `client_ts` | timestamptz | yes |  |
| `server_ts` | timestamptz |  |  |
| `counted` | boolean |  |  |
| `weight_applied` | smallint |  |  |
| `client_event_id` | varchar(64) |  |  |

Constraints: `proctoring_events_severity_chk`, `proctoring_events_layer_chk`, `proctoring_events_client_id_uniq`

### `results`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `attempt_id` | uuid |  | FK → `attempts`; unique |
| `total_points` | numeric(7, 2) |  |  |
| `earned_points` | numeric(7, 2) |  |  |
| `percentage` | numeric(5, 2) |  |  |
| `band` | varchar(10) |  | one of: strong, good, average, weak |
| `passed` | boolean |  |  |
| `section_scores` | jsonb |  |  |
| `skill_scores` | jsonb |  |  |
| `answered_count` | smallint |  |  |
| `correct_count` | smallint |  |  |
| `time_used_sec` | integer |  |  |
| `integrity_score` | smallint |  |  |
| `integrity_label` | varchar(10) |  | one of: high, medium, low |
| `integrity_flags` | jsonb |  |  |
| `coding_pending` | boolean |  |  |
| `verification_id` | varchar(24) |  | unique |
| `recommendation` | text |  |  |
| `recommended_by_id` | uuid | yes | FK → `users` |
| `recommended_at` | timestamptz | yes |  |
| `pdf_path` | varchar(300) |  |  |
| `pdf_generated_at` | timestamptz | yes |  |
| `similarity_flags` | jsonb |  |  |
| `computed_at` | timestamptz |  |  |

Constraints: `results_band_chk`, `results_integrity_label_chk`

### `llm_calls`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `feature` | varchar(60) |  |  |
| `provider` | varchar(30) |  |  |
| `model` | varchar(100) |  |  |
| `via_fallback` | boolean |  |  |
| `tokens_in` | integer |  |  |
| `tokens_out` | integer |  |  |
| `latency_ms` | integer |  |  |
| `outcome` | varchar(20) |  |  |
| `error` | text |  |  |
| `related_type` | varchar(40) |  |  |
| `related_id` | uuid | yes |  |
| `created_by_id` | uuid | yes | FK → `users` |

Constraints: `llm_calls_outcome_chk`

### `ai_jobs`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `kind` | varchar(30) |  | one of: jd_extract, resume_parse, generate_paper, regenerate_question, coding_generate, coding_verify, bulk_upload |
| `status` | varchar(10) |  | one of: queued, running, done, failed |
| `progress` | smallint |  |  |
| `target_type` | varchar(40) |  |  |
| `target_id` | uuid | yes |  |
| `params` | jsonb |  |  |
| `result` | jsonb |  |  |
| `error` | text |  |  |
| `attempts` | smallint |  |  |
| `created_by_id` | uuid | yes | FK → `users` |
| `started_at` | timestamptz | yes |  |
| `finished_at` | timestamptz | yes |  |

Constraints: `ai_jobs_kind_chk`, `ai_jobs_status_chk`

### `audit_log`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | bigint |  | PK |
| `actor_type` | varchar(20) |  | one of: user, candidate, system, support, control |
| `actor_id` | uuid | yes |  |
| `actor_email` | varchar(254) |  |  |
| `action` | varchar(80) |  |  |
| `entity_type` | varchar(60) |  |  |
| `entity_id` | varchar(64) |  |  |
| `detail` | jsonb |  |  |
| `ip` | inet | yes |  |
| `user_agent` | varchar(400) |  |  |
| `created_at` | timestamptz |  |  |

Constraints: `audit_log_actor_type_chk`

### `outbox`

Notifications and side effects produced inside a transaction and processed afterwards.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | uuid |  | PK |
| `created_at` | timestamptz |  |  |
| `updated_at` | timestamptz |  |  |
| `event_type` | varchar(60) |  |  |
| `payload` | jsonb |  |  |
| `processed_at` | timestamptz | yes |  |
| `attempts` | smallint |  |  |
| `last_error` | text |  |  |
