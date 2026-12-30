-- =====================================================================
-- Pramanix tenant install - step 1: schema                  (generated 2026-11-27 22:40)
--
-- Database pmx_tenants (shared install, django-tenants: one schema per client).
--   public        install-wide tables (tenancy_client, tenancy_domain, candidates, candidate_otps,
--                 candidate_sessions, candidate_invitation_index, report_shares, catalog_*,
--                 control_outbox, internal_jobs, support_sessions, django bookkeeping)
--   t_demo        demo client schema with all client tables, org settings and two dev users:
--                 admin@demo.test / hr@demo.test  password Demo@12345  (DEV ONLY - delete for production)
--
-- Run AFTER 00_create_role_and_database.sql, connected as pmx_app:
--   psql -h localhost -p 5432 -U pmx_app -d pmx_tenants -v ON_ERROR_STOP=1 -f 01_pramanix_schema.sql
-- New clients are NOT created by SQL: the app creates each client schema
-- (python manage.py provision_tenant ... or the Product Admin internal API), which runs the same migrations.
-- =====================================================================

--
-- PostgreSQL database dump
--


-- Dumped from database version 18.7
-- Dumped by pg_dump version 18.7

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: t_demo; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA "t_demo";


--
-- Name: citext; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS "citext" WITH SCHEMA "public";


SET default_tablespace = '';

SET default_table_access_method = "heap";

--
-- Name: candidate_invitation_index; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."candidate_invitation_index" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "invitation_id" "uuid" NOT NULL,
    "org_name" character varying(200) NOT NULL,
    "assessment_title" character varying(300) NOT NULL,
    "role_title" character varying(300) NOT NULL,
    "duration_min" integer NOT NULL,
    "question_count" integer NOT NULL,
    "status" character varying(20) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "started_at" timestamp with time zone,
    "submitted_at" timestamp with time zone,
    "report_allowed" boolean NOT NULL,
    "report_mode" character varying(20) NOT NULL,
    "candidate_id" "uuid" NOT NULL,
    "client_id" "uuid" NOT NULL,
    CONSTRAINT "candidate_invitation_index_duration_min_check" CHECK (("duration_min" >= 0)),
    CONSTRAINT "candidate_invitation_index_question_count_check" CHECK (("question_count" >= 0)),
    CONSTRAINT "cii_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['pending'::character varying, 'in_progress'::character varying, 'submitted'::character varying, 'expired'::character varying, 'superseded'::character varying])::"text"[])))
);


--
-- Name: candidate_otps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."candidate_otps" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "email" "public"."citext" NOT NULL,
    "code_hash" character varying(64) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "attempts" smallint DEFAULT 0 NOT NULL,
    "locked_until" timestamp with time zone,
    "consumed_at" timestamp with time zone,
    "request_ip" "inet",
    CONSTRAINT "candidate_otps_attempts_check" CHECK (("attempts" >= 0))
);


--
-- Name: candidate_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."candidate_sessions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "refresh_token_hash" character varying(64) NOT NULL,
    "ip" "inet",
    "user_agent" character varying(400) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "revoked_at" timestamp with time zone,
    "last_seen_at" timestamp with time zone,
    "candidate_id" "uuid" NOT NULL
);


--
-- Name: candidates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."candidates" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "email" "public"."citext" NOT NULL,
    "name" character varying(200) NOT NULL,
    "phone" character varying(40) NOT NULL,
    "status" character varying(20) NOT NULL,
    "preferred_language" character varying(15) NOT NULL,
    "last_login_at" timestamp with time zone,
    "deletion_requested_at" timestamp with time zone,
    "deleted_at" timestamp with time zone,
    CONSTRAINT "candidates_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['active'::character varying, 'deletion_requested'::character varying, 'deleted'::character varying])::"text"[])))
);


--
-- Name: catalog_plans; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_plans" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "code" character varying(50) NOT NULL,
    "name" character varying(100) NOT NULL,
    "hr_seats" integer,
    "assessments_per_month" integer,
    "ai_tokens_per_month" bigint,
    "coding_enabled" boolean NOT NULL,
    "proctoring_layers_allowed" "jsonb" NOT NULL,
    "is_active" boolean NOT NULL,
    "catalog_version" integer NOT NULL,
    CONSTRAINT "catalog_plans_ai_tokens_per_month_check" CHECK (("ai_tokens_per_month" >= 0)),
    CONSTRAINT "catalog_plans_assessments_per_month_check" CHECK (("assessments_per_month" >= 0)),
    CONSTRAINT "catalog_plans_catalog_version_check" CHECK (("catalog_version" >= 0)),
    CONSTRAINT "catalog_plans_hr_seats_check" CHECK (("hr_seats" >= 0))
);


--
-- Name: catalog_prompts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_prompts" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "feature" character varying(60) NOT NULL,
    "version" integer NOT NULL,
    "system_prompt" "text" NOT NULL,
    "user_template" "text" NOT NULL,
    "json_schema" "jsonb" NOT NULL,
    "model_tier" character varying(10) NOT NULL,
    "is_active" boolean NOT NULL,
    "catalog_version" integer NOT NULL,
    CONSTRAINT "catalog_prompts_catalog_version_check" CHECK (("catalog_version" >= 0)),
    CONSTRAINT "catalog_prompts_tier_chk" CHECK ((("model_tier")::"text" = ANY ((ARRAY['nano'::character varying, 'gen'::character varying])::"text"[]))),
    CONSTRAINT "catalog_prompts_version_check" CHECK (("version" >= 0))
);


--
-- Name: catalog_settings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_settings" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "key" character varying(100) NOT NULL,
    "value" "jsonb" NOT NULL,
    "version" integer NOT NULL,
    CONSTRAINT "catalog_settings_version_check" CHECK (("version" >= 0))
);


--
-- Name: catalog_skill_aliases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_skill_aliases" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "alias" "public"."citext" NOT NULL,
    "status" character varying(20) NOT NULL,
    "catalog_version" integer NOT NULL,
    "skill_id" "uuid",
    CONSTRAINT "catalog_skill_aliases_catalog_version_check" CHECK (("catalog_version" >= 0)),
    CONSTRAINT "catalog_skill_aliases_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['approved'::character varying, 'pending'::character varying])::"text"[])))
);


--
-- Name: catalog_skills; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_skills" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "name" "public"."citext" NOT NULL,
    "category" character varying(100) NOT NULL,
    "is_active" boolean NOT NULL,
    "catalog_version" integer NOT NULL,
    CONSTRAINT "catalog_skills_catalog_version_check" CHECK (("catalog_version" >= 0))
);


--
-- Name: catalog_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."catalog_versions" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "kind" character varying(20) NOT NULL,
    "version" integer NOT NULL,
    "synced_at" timestamp with time zone,
    CONSTRAINT "catalog_versions_version_check" CHECK (("version" >= 0))
);


--
-- Name: control_outbox; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."control_outbox" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "event_id" "uuid" NOT NULL,
    "type" character varying(20) NOT NULL,
    "payload" "jsonb" NOT NULL,
    "sent_at" timestamp with time zone,
    "attempts" integer DEFAULT 0 NOT NULL,
    "last_error" "text" NOT NULL,
    CONSTRAINT "control_outbox_attempts_check" CHECK (("attempts" >= 0)),
    CONSTRAINT "control_outbox_type_chk" CHECK ((("type")::"text" = ANY ((ARRAY['usage'::character varying, 'heartbeat'::character varying, 'alias_pending'::character varying, 'tenant_status'::character varying])::"text"[])))
);


--
-- Name: django_content_type; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."django_content_type" (
    "id" integer NOT NULL,
    "app_label" character varying(100) NOT NULL,
    "model" character varying(100) NOT NULL
);


--
-- Name: django_content_type_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE "public"."django_content_type" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "public"."django_content_type_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."django_migrations" (
    "id" bigint NOT NULL,
    "app" character varying(255) NOT NULL,
    "name" character varying(255) NOT NULL,
    "applied" timestamp with time zone NOT NULL
);


--
-- Name: django_migrations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE "public"."django_migrations" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "public"."django_migrations_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_session; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."django_session" (
    "session_key" character varying(40) NOT NULL,
    "session_data" "text" NOT NULL,
    "expire_date" timestamp with time zone NOT NULL
);


--
-- Name: internal_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."internal_jobs" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "job_id" character varying(100) NOT NULL,
    "action" character varying(50) NOT NULL,
    "slug" character varying(63) NOT NULL,
    "status" character varying(20) NOT NULL,
    "request" "jsonb" NOT NULL,
    "response" "jsonb" NOT NULL,
    "error" "text" NOT NULL,
    "finished_at" timestamp with time zone,
    CONSTRAINT "internal_jobs_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['running'::character varying, 'done'::character varying, 'failed'::character varying])::"text"[])))
);


--
-- Name: report_shares; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."report_shares" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "public_id" character varying(24) NOT NULL,
    "invitation_id" "uuid" NOT NULL,
    "verification_id" character varying(24) NOT NULL,
    "snapshot" "jsonb" NOT NULL,
    "og_image_key" character varying(300) NOT NULL,
    "enabled" boolean NOT NULL,
    "view_count" integer DEFAULT 0 NOT NULL,
    "revoked_at" timestamp with time zone,
    "revoked_reason" character varying(40) NOT NULL,
    "candidate_id" "uuid" NOT NULL,
    "client_id" "uuid" NOT NULL,
    CONSTRAINT "report_shares_view_count_check" CHECK (("view_count" >= 0))
);


--
-- Name: support_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."support_sessions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "control_request_id" "uuid",
    "admin_email" character varying(254) NOT NULL,
    "reason" "text" NOT NULL,
    "token_hash" character varying(64) NOT NULL,
    "starts_at" timestamp with time zone NOT NULL,
    "ends_at" timestamp with time zone NOT NULL,
    "revoked_at" timestamp with time zone,
    "last_used_at" timestamp with time zone,
    "client_id" "uuid" NOT NULL
);


--
-- Name: tenancy_client; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."tenancy_client" (
    "schema_name" character varying(63) NOT NULL,
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "control_tenant_id" "uuid",
    "slug" character varying(63) NOT NULL,
    "name" character varying(200) NOT NULL,
    "status" character varying(20) NOT NULL,
    "plan_code" character varying(50) NOT NULL,
    "limits" "jsonb" NOT NULL,
    "storage_bucket" character varying(63) NOT NULL,
    "schema_version" character varying(50) NOT NULL,
    "created_on" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "activated_at" timestamp with time zone,
    "suspended_at" timestamp with time zone,
    "closed_at" timestamp with time zone,
    "drop_after" timestamp with time zone,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    CONSTRAINT "tenancy_client_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['provisioning'::character varying, 'active'::character varying, 'suspended'::character varying, 'closed'::character varying, 'failed'::character varying])::"text"[])))
);


--
-- Name: tenancy_domain; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE "public"."tenancy_domain" (
    "domain" character varying(253) NOT NULL,
    "is_primary" boolean NOT NULL,
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "tenant_id" "uuid" NOT NULL
);


--
-- Name: ai_jobs; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."ai_jobs" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "kind" character varying(30) NOT NULL,
    "status" character varying(10) NOT NULL,
    "progress" smallint NOT NULL,
    "target_type" character varying(40) NOT NULL,
    "target_id" "uuid",
    "params" "jsonb" NOT NULL,
    "result" "jsonb" NOT NULL,
    "error" "text" NOT NULL,
    "attempts" smallint NOT NULL,
    "started_at" timestamp with time zone,
    "finished_at" timestamp with time zone,
    "created_by_id" "uuid",
    CONSTRAINT "ai_jobs_attempts_check" CHECK (("attempts" >= 0)),
    CONSTRAINT "ai_jobs_kind_chk" CHECK ((("kind")::"text" = ANY ((ARRAY['jd_extract'::character varying, 'resume_parse'::character varying, 'generate_paper'::character varying, 'regenerate_question'::character varying, 'coding_generate'::character varying, 'coding_verify'::character varying, 'bulk_upload'::character varying])::"text"[]))),
    CONSTRAINT "ai_jobs_progress_check" CHECK (("progress" >= 0)),
    CONSTRAINT "ai_jobs_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['queued'::character varying, 'running'::character varying, 'done'::character varying, 'failed'::character varying])::"text"[])))
);


--
-- Name: answers; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."answers" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "selected" "jsonb" NOT NULL,
    "is_correct" boolean,
    "points_awarded" numeric(6,2),
    "time_spent_ms" integer DEFAULT 0 NOT NULL,
    "change_count" smallint DEFAULT 0 NOT NULL,
    "first_answered_at" timestamp with time zone,
    "answered_at" timestamp with time zone,
    "question_id" "uuid" NOT NULL,
    "attempt_id" "uuid" NOT NULL,
    CONSTRAINT "answers_change_count_check" CHECK (("change_count" >= 0)),
    CONSTRAINT "answers_time_spent_ms_check" CHECK (("time_spent_ms" >= 0))
);


--
-- Name: applications; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."applications" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "status" character varying(20) NOT NULL,
    "match_score" smallint,
    "match_breakdown" "jsonb" NOT NULL,
    "status_note" character varying(500) NOT NULL,
    "status_changed_at" timestamp with time zone,
    "owner_id" "uuid" NOT NULL,
    "jd_id" "uuid" NOT NULL,
    "org_candidate_id" "uuid" NOT NULL,
    CONSTRAINT "applications_match_score_check" CHECK (("match_score" >= 0)),
    CONSTRAINT "applications_match_score_chk" CHECK ((("match_score" IS NULL) OR ("match_score" <= 100))),
    CONSTRAINT "applications_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['added'::character varying, 'scanned'::character varying, 'assessment_sent'::character varying, 'in_progress'::character varying, 'submitted'::character varying, 'shortlisted'::character varying, 'rejected'::character varying])::"text"[])))
);


--
-- Name: assessment_proctoring; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."assessment_proctoring" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "assessment_id" "uuid" NOT NULL,
    "layer1_enabled" boolean NOT NULL,
    "max_focus_events" smallint NOT NULL,
    "block_copy_paste" boolean NOT NULL,
    "detect_second_monitor" boolean NOT NULL,
    "layer2_enabled" boolean NOT NULL,
    "snapshot_interval_sec" smallint NOT NULL,
    "face_detection" boolean NOT NULL,
    "mic_check" boolean NOT NULL,
    "layer3_enabled" boolean NOT NULL,
    "layer4_enabled" boolean NOT NULL,
    "shuffle" boolean NOT NULL,
    "per_question_timer" boolean NOT NULL,
    "no_back_navigation" boolean NOT NULL,
    "frozen_at" timestamp with time zone,
    CONSTRAINT "assessment_proctoring_max_focus_events_check" CHECK (("max_focus_events" >= 0)),
    CONSTRAINT "assessment_proctoring_snapshot_interval_sec_check" CHECK (("snapshot_interval_sec" >= 0))
);


--
-- Name: assessment_questions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."assessment_questions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "section" character varying(10) NOT NULL,
    "sequence" smallint NOT NULL,
    "points" numeric(5,2) NOT NULL,
    "time_limit_sec" integer,
    "source" character varying(10) NOT NULL,
    "snapshot" "jsonb" NOT NULL,
    "validation_issues" "jsonb" NOT NULL,
    "assessment_id" "uuid" NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "assessment_questions_section_chk" CHECK ((("section")::"text" = ANY ((ARRAY['mcq'::character varying, 'coding'::character varying])::"text"[]))),
    CONSTRAINT "assessment_questions_sequence_check" CHECK (("sequence" >= 0)),
    CONSTRAINT "assessment_questions_time_limit_sec_check" CHECK (("time_limit_sec" >= 0))
);


--
-- Name: assessments; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."assessments" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "title" character varying(300) NOT NULL,
    "purpose" character varying(20) NOT NULL,
    "status" character varying(20) NOT NULL,
    "language" character varying(15) NOT NULL,
    "skills" "jsonb" NOT NULL,
    "difficulty_profile" character varying(10) NOT NULL,
    "difficulty_mix" "jsonb" NOT NULL,
    "question_count" smallint NOT NULL,
    "coding_count" smallint NOT NULL,
    "duration_min" smallint NOT NULL,
    "pass_threshold" smallint NOT NULL,
    "negative_marking" boolean NOT NULL,
    "bank_mix_pct" smallint NOT NULL,
    "ai_instruction" "text" NOT NULL,
    "generation_progress" smallint NOT NULL,
    "generation_error" "text" NOT NULL,
    "approved_at" timestamp with time zone,
    "application_id" "uuid",
    "approved_by_id" "uuid",
    "created_by_id" "uuid" NOT NULL,
    "jd_id" "uuid",
    "org_candidate_id" "uuid",
    "template_id" "uuid",
    CONSTRAINT "assessments_bank_mix_pct_check" CHECK (("bank_mix_pct" >= 0)),
    CONSTRAINT "assessments_coding_count_check" CHECK (("coding_count" >= 0)),
    CONSTRAINT "assessments_duration_chk" CHECK ((("duration_min" >= 10) AND ("duration_min" <= 180))),
    CONSTRAINT "assessments_duration_min_check" CHECK (("duration_min" >= 0)),
    CONSTRAINT "assessments_generation_progress_check" CHECK (("generation_progress" >= 0)),
    CONSTRAINT "assessments_pass_chk" CHECK ((("pass_threshold" >= 30) AND ("pass_threshold" <= 90))),
    CONSTRAINT "assessments_pass_threshold_check" CHECK (("pass_threshold" >= 0)),
    CONSTRAINT "assessments_profile_chk" CHECK ((("difficulty_profile")::"text" = ANY ((ARRAY['junior'::character varying, 'mid'::character varying, 'senior'::character varying, 'custom'::character varying])::"text"[]))),
    CONSTRAINT "assessments_purpose_chk" CHECK ((("purpose")::"text" = ANY ((ARRAY['jd_based'::character varying, 'skill_based'::character varying, 'template'::character varying])::"text"[]))),
    CONSTRAINT "assessments_question_count_check" CHECK (("question_count" >= 0)),
    CONSTRAINT "assessments_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['draft'::character varying, 'generating'::character varying, 'review'::character varying, 'approved'::character varying, 'archived'::character varying])::"text"[])))
);


--
-- Name: attempt_questions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."attempt_questions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "sequence" smallint NOT NULL,
    "served_at" timestamp with time zone,
    "deadline_at" timestamp with time zone,
    "answered_at" timestamp with time zone,
    "marked_for_review" boolean NOT NULL,
    "locked" boolean NOT NULL,
    "assessment_question_id" "uuid" NOT NULL,
    "attempt_id" "uuid" NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "attempt_questions_sequence_check" CHECK (("sequence" >= 0))
);


--
-- Name: attempt_sessions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."attempt_sessions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "session_key" character varying(64) NOT NULL,
    "ip" "inet",
    "user_agent" character varying(400) NOT NULL,
    "device_fingerprint" character varying(128) NOT NULL,
    "screen_count" smallint,
    "started_at" timestamp with time zone NOT NULL,
    "last_seen_at" timestamp with time zone,
    "ended_at" timestamp with time zone,
    "end_reason" character varying(40) NOT NULL,
    "attempt_id" "uuid" NOT NULL,
    CONSTRAINT "attempt_sessions_screen_count_check" CHECK (("screen_count" >= 0))
);


--
-- Name: attempts; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."attempts" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "candidate_id" "uuid" NOT NULL,
    "status" character varying(20) NOT NULL,
    "started_at" timestamp with time zone NOT NULL,
    "deadline_at" timestamp with time zone NOT NULL,
    "submitted_at" timestamp with time zone,
    "submit_reason" character varying(20) NOT NULL,
    "question_order" "jsonb" NOT NULL,
    "option_orders" "jsonb" NOT NULL,
    "current_seq" smallint NOT NULL,
    "focus_events" smallint DEFAULT 0 NOT NULL,
    "active_session_key" character varying(64) NOT NULL,
    "reference_photo_path" character varying(300) NOT NULL,
    "proctoring_status" character varying(10) NOT NULL,
    "paused_reason" character varying(40) NOT NULL,
    "start_ip" "inet",
    "last_ip" "inet",
    "proctoring" "jsonb" NOT NULL,
    "media_deleted_at" timestamp with time zone,
    "assessment_id" "uuid" NOT NULL,
    "invitation_id" "uuid" NOT NULL,
    CONSTRAINT "attempts_current_seq_check" CHECK (("current_seq" >= 0)),
    CONSTRAINT "attempts_focus_events_check" CHECK (("focus_events" >= 0)),
    CONSTRAINT "attempts_proctoring_status_chk" CHECK ((("proctoring_status")::"text" = ANY ((ARRAY['none'::character varying, 'active'::character varying, 'paused'::character varying])::"text"[]))),
    CONSTRAINT "attempts_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['in_progress'::character varying, 'submitted'::character varying])::"text"[]))),
    CONSTRAINT "attempts_submit_reason_chk" CHECK ((("submit_reason")::"text" = ANY ((ARRAY['manual'::character varying, 'timeout'::character varying, 'focus_limit'::character varying, 'superseded'::character varying, ''::character varying])::"text"[])))
);


--
-- Name: audit_log; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."audit_log" (
    "id" bigint NOT NULL,
    "actor_type" character varying(20) NOT NULL,
    "actor_id" "uuid",
    "actor_email" character varying(254) NOT NULL,
    "action" character varying(80) NOT NULL,
    "entity_type" character varying(60) NOT NULL,
    "entity_id" character varying(64) NOT NULL,
    "detail" "jsonb" NOT NULL,
    "ip" "inet",
    "user_agent" character varying(400) NOT NULL,
    "created_at" timestamp with time zone NOT NULL,
    CONSTRAINT "audit_log_actor_type_chk" CHECK ((("actor_type")::"text" = ANY ((ARRAY['user'::character varying, 'candidate'::character varying, 'system'::character varying, 'support'::character varying, 'control'::character varying])::"text"[])))
);


--
-- Name: audit_log_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."audit_log" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."audit_log_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_group; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."auth_group" (
    "id" integer NOT NULL,
    "name" character varying(150) NOT NULL
);


--
-- Name: auth_group_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."auth_group" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."auth_group_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_group_permissions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."auth_group_permissions" (
    "id" bigint NOT NULL,
    "group_id" integer NOT NULL,
    "permission_id" integer NOT NULL
);


--
-- Name: auth_group_permissions_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."auth_group_permissions" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."auth_group_permissions_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: auth_permission; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."auth_permission" (
    "id" integer NOT NULL,
    "name" character varying(255) NOT NULL,
    "content_type_id" integer NOT NULL,
    "codename" character varying(100) NOT NULL
);


--
-- Name: auth_permission_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."auth_permission" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."auth_permission_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: candidate_skills; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."candidate_skills" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "skill_name" "public"."citext" NOT NULL,
    "catalog_skill_id" "uuid",
    "years" numeric(4,1),
    "source" character varying(5) NOT NULL,
    "org_candidate_id" "uuid" NOT NULL,
    CONSTRAINT "candidate_skills_source_chk" CHECK ((("source")::"text" = ANY ((ARRAY['ai'::character varying, 'hr'::character varying])::"text"[])))
);


--
-- Name: coding_problems; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."coding_problems" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "question_id" "uuid" NOT NULL,
    "input_format" "text" NOT NULL,
    "output_format" "text" NOT NULL,
    "constraints" "text" NOT NULL,
    "examples" "jsonb" NOT NULL,
    "time_limit_ms" integer NOT NULL,
    "memory_mb" integer NOT NULL,
    "allowed_languages" "jsonb" NOT NULL,
    "reference_language" character varying(20) NOT NULL,
    "reference_solution_enc" "text" NOT NULL,
    "verification_status" character varying(20) NOT NULL,
    "verification_attempts" smallint DEFAULT 0 NOT NULL,
    "verified_at" timestamp with time zone,
    "verification_detail" "jsonb" NOT NULL,
    CONSTRAINT "coding_problems_mem_chk" CHECK ((("memory_mb" >= 64) AND ("memory_mb" <= 512))),
    CONSTRAINT "coding_problems_memory_mb_check" CHECK (("memory_mb" >= 0)),
    CONSTRAINT "coding_problems_time_chk" CHECK ((("time_limit_ms" >= 1000) AND ("time_limit_ms" <= 10000))),
    CONSTRAINT "coding_problems_time_limit_ms_check" CHECK (("time_limit_ms" >= 0)),
    CONSTRAINT "coding_problems_verif_chk" CHECK ((("verification_status")::"text" = ANY ((ARRAY['pending'::character varying, 'passed'::character varying, 'failed'::character varying, 'needs_fix'::character varying])::"text"[]))),
    CONSTRAINT "coding_problems_verification_attempts_check" CHECK (("verification_attempts" >= 0))
);


--
-- Name: coding_submissions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."coding_submissions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "language" character varying(20) NOT NULL,
    "source_code" "text" NOT NULL,
    "status" character varying(20) NOT NULL,
    "submit_count" smallint NOT NULL,
    "passed_weight" numeric(7,2) NOT NULL,
    "total_weight" numeric(7,2) NOT NULL,
    "passed_cases" smallint NOT NULL,
    "total_cases" smallint NOT NULL,
    "points_earned" numeric(6,2) NOT NULL,
    "compile_output" "text" NOT NULL,
    "judge0_batch_id" character varying(200) NOT NULL,
    "auto_submitted" boolean NOT NULL,
    "grade_attempts" smallint NOT NULL,
    "submitted_at" timestamp with time zone NOT NULL,
    "graded_at" timestamp with time zone,
    "attempt_id" "uuid" NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "coding_submissions_grade_attempts_check" CHECK (("grade_attempts" >= 0)),
    CONSTRAINT "coding_submissions_passed_cases_check" CHECK (("passed_cases" >= 0)),
    CONSTRAINT "coding_submissions_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['queued'::character varying, 'running'::character varying, 'graded'::character varying, 'error'::character varying, 'pending_regrade'::character varying])::"text"[]))),
    CONSTRAINT "coding_submissions_submit_count_check" CHECK (("submit_count" >= 0)),
    CONSTRAINT "coding_submissions_total_cases_check" CHECK (("total_cases" >= 0))
);


--
-- Name: consents; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."consents" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "candidate_id" "uuid" NOT NULL,
    "scopes" "jsonb" NOT NULL,
    "text_version" character varying(20) NOT NULL,
    "language" character varying(15) NOT NULL,
    "retention_days_shown" smallint,
    "accepted_at" timestamp with time zone,
    "declined_at" timestamp with time zone,
    "ip" "inet",
    "user_agent" character varying(400) NOT NULL,
    "attempt_id" "uuid",
    "invitation_id" "uuid" NOT NULL,
    CONSTRAINT "consents_retention_days_shown_check" CHECK (("retention_days_shown" >= 0))
);


--
-- Name: django_content_type; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."django_content_type" (
    "id" integer NOT NULL,
    "app_label" character varying(100) NOT NULL,
    "model" character varying(100) NOT NULL
);


--
-- Name: django_content_type_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."django_content_type" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."django_content_type_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_migrations; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."django_migrations" (
    "id" bigint NOT NULL,
    "app" character varying(255) NOT NULL,
    "name" character varying(255) NOT NULL,
    "applied" timestamp with time zone NOT NULL
);


--
-- Name: django_migrations_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."django_migrations" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."django_migrations_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: django_session; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."django_session" (
    "session_key" character varying(40) NOT NULL,
    "session_data" "text" NOT NULL,
    "expire_date" timestamp with time zone NOT NULL
);


--
-- Name: invitations; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."invitations" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "candidate_id" "uuid" NOT NULL,
    "token_hash" character varying(64) NOT NULL,
    "token_enc" "text" NOT NULL,
    "status" character varying(20) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "message" "text" NOT NULL,
    "sent_at" timestamp with time zone,
    "email_sent" boolean NOT NULL,
    "reminder_sent_at" timestamp with time zone,
    "reissue_reason" character varying(500) NOT NULL,
    "consent_declined_at" timestamp with time zone,
    "application_id" "uuid",
    "assessment_id" "uuid" NOT NULL,
    "org_candidate_id" "uuid" NOT NULL,
    "reissue_of_id" "uuid",
    "sent_by_id" "uuid" NOT NULL,
    "superseded_by_id" "uuid",
    CONSTRAINT "invitations_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['pending'::character varying, 'in_progress'::character varying, 'submitted'::character varying, 'expired'::character varying, 'superseded'::character varying])::"text"[])))
);


--
-- Name: jd_skills; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."jd_skills" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "skill_name" "public"."citext" NOT NULL,
    "catalog_skill_id" "uuid",
    "importance" character varying(10) NOT NULL,
    "weight" numeric(4,2) NOT NULL,
    "expected_years" numeric(4,1),
    "jd_id" "uuid" NOT NULL,
    CONSTRAINT "jd_skills_importance_chk" CHECK ((("importance")::"text" = ANY ((ARRAY['core'::character varying, 'nice'::character varying])::"text"[])))
);


--
-- Name: job_descriptions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."job_descriptions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "title" character varying(200) NOT NULL,
    "department" character varying(120) NOT NULL,
    "location" character varying(120) NOT NULL,
    "employment_type" character varying(20) NOT NULL,
    "experience_min" numeric(4,1) NOT NULL,
    "experience_max" numeric(4,1) NOT NULL,
    "description_text" "text" NOT NULL,
    "source_file_path" character varying(300) NOT NULL,
    "seniority" character varying(10) NOT NULL,
    "status" character varying(10) NOT NULL,
    "extraction_status" character varying(20) NOT NULL,
    "embedding" double precision[],
    "opened_at" timestamp with time zone,
    "closed_at" timestamp with time zone,
    "owner_id" "uuid" NOT NULL,
    CONSTRAINT "job_descriptions_emp_type_chk" CHECK ((("employment_type")::"text" = ANY ((ARRAY['full_time'::character varying, 'part_time'::character varying, 'contract'::character varying, 'internship'::character varying])::"text"[]))),
    CONSTRAINT "job_descriptions_exp_range_chk" CHECK (("experience_min" <= "experience_max")),
    CONSTRAINT "job_descriptions_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['draft'::character varying, 'open'::character varying, 'closed'::character varying])::"text"[])))
);


--
-- Name: llm_calls; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."llm_calls" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "feature" character varying(60) NOT NULL,
    "provider" character varying(30) NOT NULL,
    "model" character varying(100) NOT NULL,
    "via_fallback" boolean NOT NULL,
    "tokens_in" integer NOT NULL,
    "tokens_out" integer NOT NULL,
    "latency_ms" integer NOT NULL,
    "outcome" character varying(20) NOT NULL,
    "error" "text" NOT NULL,
    "related_type" character varying(40) NOT NULL,
    "related_id" "uuid",
    "created_by_id" "uuid",
    CONSTRAINT "llm_calls_latency_ms_check" CHECK (("latency_ms" >= 0)),
    CONSTRAINT "llm_calls_outcome_chk" CHECK ((("outcome")::"text" = ANY ((ARRAY['ok'::character varying, 'error'::character varying, 'invalid'::character varying])::"text"[]))),
    CONSTRAINT "llm_calls_tokens_in_check" CHECK (("tokens_in" >= 0)),
    CONSTRAINT "llm_calls_tokens_out_check" CHECK (("tokens_out" >= 0))
);


--
-- Name: llm_config; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."llm_config" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "id" smallint NOT NULL,
    "mode" character varying(20) NOT NULL,
    "provider" character varying(30) NOT NULL,
    "base_url" character varying(300) NOT NULL,
    "api_version" character varying(40) NOT NULL,
    "api_key_enc" "text" NOT NULL,
    "model_small" character varying(100) NOT NULL,
    "model_large" character varying(100) NOT NULL,
    "model_embedding" character varying(100) NOT NULL,
    "fallback_to_platform" boolean NOT NULL,
    "last_tested_at" timestamp with time zone,
    "last_test_ok" boolean,
    "last_test_message" character varying(500) NOT NULL,
    CONSTRAINT "llm_config_id_check" CHECK (("id" >= 0)),
    CONSTRAINT "llm_config_mode_chk" CHECK ((("mode")::"text" = ANY ((ARRAY['platform'::character varying, 'custom'::character varying])::"text"[]))),
    CONSTRAINT "llm_config_singleton_chk" CHECK (("id" = 1))
);


--
-- Name: org_candidates; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."org_candidates" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "candidate_id" "uuid",
    "email" "public"."citext" NOT NULL,
    "name" character varying(200) NOT NULL,
    "phone" character varying(40) NOT NULL,
    "location" character varying(120) NOT NULL,
    "current_title" character varying(200) NOT NULL,
    "total_experience_years" numeric(4,1),
    "resume_path" character varying(300) NOT NULL,
    "resume_filename" character varying(255) NOT NULL,
    "resume_text" "text" NOT NULL,
    "resume_sha256" character varying(64) NOT NULL,
    "parsed" "jsonb" NOT NULL,
    "parse_status" character varying(10) NOT NULL,
    "parse_error" character varying(500) NOT NULL,
    "embedding" double precision[],
    "notes" "text" NOT NULL,
    "anonymised_at" timestamp with time zone,
    "owner_id" "uuid" NOT NULL,
    CONSTRAINT "org_candidates_parse_status_chk" CHECK ((("parse_status")::"text" = ANY ((ARRAY['none'::character varying, 'pending'::character varying, 'parsed'::character varying, 'failed'::character varying])::"text"[])))
);


--
-- Name: org_settings; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."org_settings" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "id" smallint NOT NULL,
    "display_name" character varying(200) NOT NULL,
    "logo_path" character varying(300) NOT NULL,
    "brand_color" character varying(7) NOT NULL,
    "report_footer" character varying(500) NOT NULL,
    "hr_contact_email" character varying(254) NOT NULL,
    "default_language" character varying(15) NOT NULL,
    "enabled_languages" "jsonb" NOT NULL,
    "timezone" character varying(60) NOT NULL,
    "default_duration_min" smallint NOT NULL,
    "default_pass_threshold" smallint NOT NULL,
    "bank_mix_pct" smallint NOT NULL,
    "negative_marking" boolean NOT NULL,
    "default_link_validity_hours" smallint NOT NULL,
    "max_focus_events" smallint NOT NULL,
    "integrity_weights" "jsonb" NOT NULL,
    "proctoring_defaults" "jsonb" NOT NULL,
    "proctoring_retention_days" smallint NOT NULL,
    "hr_sees_all_candidates" boolean NOT NULL,
    "report_mode" character varying(20) NOT NULL,
    "retention_days" smallint NOT NULL,
    CONSTRAINT "org_settings_bank_mix_pct_check" CHECK (("bank_mix_pct" >= 0)),
    CONSTRAINT "org_settings_default_duration_min_check" CHECK (("default_duration_min" >= 0)),
    CONSTRAINT "org_settings_default_link_validity_hours_check" CHECK (("default_link_validity_hours" >= 0)),
    CONSTRAINT "org_settings_default_pass_threshold_check" CHECK (("default_pass_threshold" >= 0)),
    CONSTRAINT "org_settings_focus_chk" CHECK ((("max_focus_events" >= 1) AND ("max_focus_events" <= 10))),
    CONSTRAINT "org_settings_id_check" CHECK (("id" >= 0)),
    CONSTRAINT "org_settings_max_focus_events_check" CHECK (("max_focus_events" >= 0)),
    CONSTRAINT "org_settings_media_retention_chk" CHECK ((("proctoring_retention_days" >= 7) AND ("proctoring_retention_days" <= 180))),
    CONSTRAINT "org_settings_proctoring_retention_days_check" CHECK (("proctoring_retention_days" >= 0)),
    CONSTRAINT "org_settings_report_mode_chk" CHECK ((("report_mode")::"text" = ANY ((ARRAY['off'::character varying, 'band'::character varying, 'score_band'::character varying])::"text"[]))),
    CONSTRAINT "org_settings_retention_chk" CHECK ((("retention_days" >= 30) AND ("retention_days" <= 730))),
    CONSTRAINT "org_settings_retention_days_check" CHECK (("retention_days" >= 0)),
    CONSTRAINT "org_settings_singleton_chk" CHECK (("id" = 1))
);


--
-- Name: outbox; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."outbox" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "event_type" character varying(60) NOT NULL,
    "payload" "jsonb" NOT NULL,
    "processed_at" timestamp with time zone,
    "attempts" smallint DEFAULT 0 NOT NULL,
    "last_error" "text" NOT NULL,
    CONSTRAINT "outbox_attempts_check" CHECK (("attempts" >= 0))
);


--
-- Name: password_resets; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."password_resets" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "token_hash" character varying(64) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "used_at" timestamp with time zone,
    "requested_ip" "inet",
    "user_id" "uuid" NOT NULL
);


--
-- Name: problem_starter_codes; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."problem_starter_codes" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "language" character varying(20) NOT NULL,
    "code" "text" NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "problem_starter_codes_lang_chk" CHECK ((("language")::"text" = ANY ((ARRAY['csharp'::character varying, 'java'::character varying, 'python'::character varying, 'javascript'::character varying])::"text"[])))
);


--
-- Name: problem_test_cases; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."problem_test_cases" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "visibility" character varying(10) NOT NULL,
    "input" "text" NOT NULL,
    "expected_output" "text" NOT NULL,
    "weight" numeric(5,2) NOT NULL,
    "sequence" smallint NOT NULL,
    "explanation" "text" NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "problem_test_cases_sequence_check" CHECK (("sequence" >= 0)),
    CONSTRAINT "problem_test_cases_vis_chk" CHECK ((("visibility")::"text" = ANY ((ARRAY['visible'::character varying, 'hidden'::character varying])::"text"[])))
);


--
-- Name: proctoring_events; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."proctoring_events" (
    "id" bigint NOT NULL,
    "layer" smallint NOT NULL,
    "type" character varying(40) NOT NULL,
    "severity" character varying(10) NOT NULL,
    "question_seq" smallint,
    "detail" "jsonb" NOT NULL,
    "snapshot_path" character varying(300) NOT NULL,
    "client_ts" timestamp with time zone,
    "server_ts" timestamp with time zone NOT NULL,
    "counted" boolean NOT NULL,
    "weight_applied" smallint NOT NULL,
    "attempt_id" "uuid" NOT NULL,
    "client_event_id" character varying(64) NOT NULL,
    CONSTRAINT "proctoring_events_layer_check" CHECK (("layer" >= 0)),
    CONSTRAINT "proctoring_events_layer_chk" CHECK ((("layer" >= 1) AND ("layer" <= 4))),
    CONSTRAINT "proctoring_events_question_seq_check" CHECK (("question_seq" >= 0)),
    CONSTRAINT "proctoring_events_severity_chk" CHECK ((("severity")::"text" = ANY ((ARRAY['info'::character varying, 'low'::character varying, 'medium'::character varying, 'high'::character varying])::"text"[]))),
    CONSTRAINT "proctoring_events_weight_applied_check" CHECK (("weight_applied" >= 0))
);


--
-- Name: proctoring_events_id_seq; Type: SEQUENCE; Schema: t_demo; Owner: -
--

ALTER TABLE "t_demo"."proctoring_events" ALTER COLUMN "id" ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME "t_demo"."proctoring_events_id_seq"
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: question_mcq; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."question_mcq" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "position" smallint NOT NULL,
    "text" "text" NOT NULL,
    "is_correct" boolean NOT NULL,
    "question_id" "uuid" NOT NULL,
    CONSTRAINT "question_mcq_position_check" CHECK (("position" >= 0))
);


--
-- Name: questions; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."questions" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "type" character varying(20) NOT NULL,
    "title" character varying(300) NOT NULL,
    "text" "text" NOT NULL,
    "skill_name" "public"."citext" NOT NULL,
    "catalog_skill_id" "uuid",
    "difficulty" character varying(10) NOT NULL,
    "explanation" "text" NOT NULL,
    "default_points" numeric(5,2) NOT NULL,
    "source" character varying(10) NOT NULL,
    "status" character varying(10) NOT NULL,
    "language" character varying(15) NOT NULL,
    "content_hash" character varying(64) NOT NULL,
    "embedding" double precision[],
    "times_served" integer DEFAULT 0 NOT NULL,
    "times_correct" integer DEFAULT 0 NOT NULL,
    "approved_at" timestamp with time zone,
    "retired_at" timestamp with time zone,
    "created_by_id" "uuid",
    "origin_question_id" "uuid",
    CONSTRAINT "questions_difficulty_chk" CHECK ((("difficulty")::"text" = ANY ((ARRAY['easy'::character varying, 'medium'::character varying, 'hard'::character varying])::"text"[]))),
    CONSTRAINT "questions_source_chk" CHECK ((("source")::"text" = ANY ((ARRAY['ai'::character varying, 'bank'::character varying, 'manual'::character varying])::"text"[]))),
    CONSTRAINT "questions_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['draft'::character varying, 'approved'::character varying, 'retired'::character varying])::"text"[]))),
    CONSTRAINT "questions_times_correct_check" CHECK (("times_correct" >= 0)),
    CONSTRAINT "questions_times_served_check" CHECK (("times_served" >= 0)),
    CONSTRAINT "questions_type_chk" CHECK ((("type")::"text" = ANY ((ARRAY['mcq_single'::character varying, 'mcq_multi'::character varying, 'true_false'::character varying, 'coding'::character varying])::"text"[])))
);


--
-- Name: results; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."results" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "total_points" numeric(7,2) NOT NULL,
    "earned_points" numeric(7,2) NOT NULL,
    "percentage" numeric(5,2) NOT NULL,
    "band" character varying(10) NOT NULL,
    "passed" boolean NOT NULL,
    "section_scores" "jsonb" NOT NULL,
    "skill_scores" "jsonb" NOT NULL,
    "answered_count" smallint NOT NULL,
    "correct_count" smallint NOT NULL,
    "time_used_sec" integer NOT NULL,
    "integrity_score" smallint NOT NULL,
    "integrity_label" character varying(10) NOT NULL,
    "integrity_flags" "jsonb" NOT NULL,
    "coding_pending" boolean NOT NULL,
    "verification_id" character varying(24) NOT NULL,
    "recommendation" "text" NOT NULL,
    "recommended_at" timestamp with time zone,
    "pdf_path" character varying(300) NOT NULL,
    "pdf_generated_at" timestamp with time zone,
    "similarity_flags" "jsonb" NOT NULL,
    "computed_at" timestamp with time zone NOT NULL,
    "attempt_id" "uuid" NOT NULL,
    "recommended_by_id" "uuid",
    CONSTRAINT "results_answered_count_check" CHECK (("answered_count" >= 0)),
    CONSTRAINT "results_band_chk" CHECK ((("band")::"text" = ANY ((ARRAY['strong'::character varying, 'good'::character varying, 'average'::character varying, 'weak'::character varying])::"text"[]))),
    CONSTRAINT "results_correct_count_check" CHECK (("correct_count" >= 0)),
    CONSTRAINT "results_integrity_label_chk" CHECK ((("integrity_label")::"text" = ANY ((ARRAY['high'::character varying, 'medium'::character varying, 'low'::character varying])::"text"[]))),
    CONSTRAINT "results_integrity_score_check" CHECK (("integrity_score" >= 0)),
    CONSTRAINT "results_time_used_sec_check" CHECK (("time_used_sec" >= 0))
);


--
-- Name: smtp_config; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."smtp_config" (
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "id" smallint NOT NULL,
    "mode" character varying(20) NOT NULL,
    "host" character varying(255) NOT NULL,
    "port" integer NOT NULL,
    "security" character varying(10) NOT NULL,
    "username" character varying(255) NOT NULL,
    "password_enc" "text" NOT NULL,
    "from_email" character varying(254) NOT NULL,
    "from_name" character varying(120) NOT NULL,
    "reply_to" character varying(254) NOT NULL,
    "fallback_to_platform" boolean NOT NULL,
    "last_tested_at" timestamp with time zone,
    "last_test_ok" boolean,
    "last_test_message" character varying(500) NOT NULL,
    CONSTRAINT "smtp_config_id_check" CHECK (("id" >= 0)),
    CONSTRAINT "smtp_config_mode_chk" CHECK ((("mode")::"text" = ANY ((ARRAY['platform'::character varying, 'custom'::character varying, 'off'::character varying])::"text"[]))),
    CONSTRAINT "smtp_config_port_check" CHECK (("port" >= 0)),
    CONSTRAINT "smtp_config_security_chk" CHECK ((("security")::"text" = ANY ((ARRAY['starttls'::character varying, 'ssl'::character varying, 'none'::character varying])::"text"[]))),
    CONSTRAINT "smtp_config_singleton_chk" CHECK (("id" = 1))
);


--
-- Name: submission_test_results; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."submission_test_results" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "passed" boolean NOT NULL,
    "status" character varying(20) NOT NULL,
    "time_ms" integer,
    "memory_kb" integer,
    "stdout" "text" NOT NULL,
    "submission_id" "uuid" NOT NULL,
    "test_case_id" "uuid" NOT NULL,
    CONSTRAINT "submission_test_results_memory_kb_check" CHECK (("memory_kb" >= 0)),
    CONSTRAINT "submission_test_results_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['accepted'::character varying, 'wrong_answer'::character varying, 'time_limit'::character varying, 'memory_limit'::character varying, 'runtime_error'::character varying, 'compile_error'::character varying])::"text"[]))),
    CONSTRAINT "submission_test_results_time_ms_check" CHECK (("time_ms" >= 0))
);


--
-- Name: user_invites; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."user_invites" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "email" "public"."citext" NOT NULL,
    "name" character varying(200) NOT NULL,
    "role" character varying(20) NOT NULL,
    "token_hash" character varying(64) NOT NULL,
    "expires_at" timestamp with time zone NOT NULL,
    "accepted_at" timestamp with time zone,
    "revoked_at" timestamp with time zone,
    "invited_by_id" "uuid",
    CONSTRAINT "user_invites_role_chk" CHECK ((("role")::"text" = ANY ((ARRAY['org_admin'::character varying, 'hr'::character varying])::"text"[])))
);


--
-- Name: users; Type: TABLE; Schema: t_demo; Owner: -
--

CREATE TABLE "t_demo"."users" (
    "id" "uuid" DEFAULT "gen_random_uuid"() NOT NULL,
    "created_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT "statement_timestamp"() NOT NULL,
    "email" "public"."citext" NOT NULL,
    "name" character varying(200) NOT NULL,
    "role" character varying(20) NOT NULL,
    "status" character varying(20) NOT NULL,
    "password_hash" character varying(255) NOT NULL,
    "last_login_at" timestamp with time zone,
    "failed_logins" smallint DEFAULT 0 NOT NULL,
    "locked_until" timestamp with time zone,
    "must_change_password" boolean DEFAULT true NOT NULL,
    "temp_password_expires_at" timestamp with time zone,
    "password_changed_at" timestamp with time zone,
    "auth_version" integer DEFAULT 1 NOT NULL,
    "preferred_language" character varying(15) NOT NULL,
    "title" character varying(120) NOT NULL,
    "totp_secret_enc" "text" NOT NULL,
    "totp_enabled" boolean NOT NULL,
    "invited_at" timestamp with time zone,
    "deactivated_at" timestamp with time zone,
    "created_by_id" "uuid",
    CONSTRAINT "users_auth_version_check" CHECK (("auth_version" >= 0)),
    CONSTRAINT "users_failed_logins_check" CHECK (("failed_logins" >= 0)),
    CONSTRAINT "users_role_chk" CHECK ((("role")::"text" = ANY ((ARRAY['org_admin'::character varying, 'hr'::character varying])::"text"[]))),
    CONSTRAINT "users_status_chk" CHECK ((("status")::"text" = ANY ((ARRAY['invited'::character varying, 'active'::character varying, 'deactivated'::character varying])::"text"[])))
);


--
-- Data for Name: candidate_invitation_index; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."candidate_invitation_index" ("id", "created_at", "updated_at", "invitation_id", "org_name", "assessment_title", "role_title", "duration_min", "question_count", "status", "expires_at", "started_at", "submitted_at", "report_allowed", "report_mode", "candidate_id", "client_id") FROM stdin;
\.


--
-- Data for Name: candidate_otps; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."candidate_otps" ("id", "created_at", "updated_at", "email", "code_hash", "expires_at", "attempts", "locked_until", "consumed_at", "request_ip") FROM stdin;
\.


--
-- Data for Name: candidate_sessions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."candidate_sessions" ("id", "created_at", "updated_at", "refresh_token_hash", "ip", "user_agent", "expires_at", "revoked_at", "last_seen_at", "candidate_id") FROM stdin;
\.


--
-- Data for Name: candidates; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."candidates" ("id", "created_at", "updated_at", "email", "name", "phone", "status", "preferred_language", "last_login_at", "deletion_requested_at", "deleted_at") FROM stdin;
\.


--
-- Data for Name: catalog_plans; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_plans" ("id", "created_at", "updated_at", "code", "name", "hr_seats", "assessments_per_month", "ai_tokens_per_month", "coding_enabled", "proctoring_layers_allowed", "is_active", "catalog_version") FROM stdin;
\.


--
-- Data for Name: catalog_prompts; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_prompts" ("id", "created_at", "updated_at", "feature", "version", "system_prompt", "user_template", "json_schema", "model_tier", "is_active", "catalog_version") FROM stdin;
2d98d950-77ac-44ce-8453-5a57ed2ba310	2026-11-27 22:40:49.228922+05:30	2026-11-27 22:40:49.228922+05:30	jd_extract	1	You are an expert technical recruiter. You read job descriptions and list the skills they require. Use the common canonical name of each skill (for example 'JavaScript', '.NET', 'PostgreSQL'). Mark a skill 'core' when the role cannot be done without it and 'nice' when it is preferred or a plus. weight is 0.5 to 2.0 (1.0 normal, higher for the most important core skills). expected_years is the years of hands-on experience the text asks for, or null. seniority is junior (up to 2 years), mid (2 to 6) or senior (over 6). Respond with a single JSON object only, no markdown fences and no commentary. Follow the JSON schema exactly; keys stay in English, values are in the requested language.	Language for any free text: {{language_name}} ({{language}}).\nJob title: {{title}}\nExperience range: {{experience_min}} to {{experience_max}} years\n\nJob description:\n<<<\n{{text}}\n>>>\n\nJSON shape: {"skills": [{"name": "...", "importance": "core|nice", "weight": 1.0, "expected_years": 3}], "seniority": "junior|mid|senior"}	{"type": "object", "required": ["skills", "seniority"], "properties": {"skills": {"type": "array", "items": {"type": "object", "required": ["name", "importance"], "properties": {"name": {"type": "string"}, "weight": {"type": "number"}, "importance": {"type": "string"}, "expected_years": {"type": ["number", "null"]}}}}, "seniority": {"type": ["string", "null"]}}}	nano	t	0
cbb58131-f888-4c3e-8345-476d2dfb4258	2026-11-27 22:40:49.230463+05:30	2026-11-27 22:40:49.231989+05:30	resume_parse	1	You extract structured data from resumes. Never invent facts; leave a field empty or null when the resume does not state it. total_experience_years is the total professional experience in years. For each skill give years of hands-on use when it can be inferred from the roles, else null. Use common canonical skill names. Respond with a single JSON object only, no markdown fences and no commentary. Follow the JSON schema exactly; keys stay in English, values are in the requested language.	Language for summary text: {{language_name}} ({{language}}).\n\nResume:\n<<<\n{{text}}\n>>>\n\nJSON shape: {"name": "", "email": "", "phone": "", "location": "", "current_title": "", "total_experience_years": 4.5, "skills": [{"name": "Python", "years": 3}], "roles": [{"title": "", "company": "", "from": "", "to": "", "years": 2}], "education": [{"degree": "", "institution": "", "year": ""}], "certifications": [""], "summary": ""}	{"type": "object", "required": ["skills", "total_experience_years"], "properties": {"name": {"type": "string"}, "email": {"type": "string"}, "phone": {"type": "string"}, "roles": {"type": "array"}, "skills": {"type": "array", "items": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}, "years": {"type": ["number", "null"]}}}}, "summary": {"type": "string"}, "location": {"type": "string"}, "education": {"type": "array"}, "current_title": {"type": "string"}, "certifications": {"type": "array"}, "total_experience_years": {"type": ["number", "null"]}}}	nano	t	0
72c55ed0-bdd8-4f57-865a-2970e351fe32	2026-11-27 22:40:49.233571+05:30	2026-11-27 22:40:49.233571+05:30	mcq_generate	1	You write fair, unambiguous multiple-choice questions for hiring assessments. Each question tests one practical concept of the given skill at the given difficulty (easy: recall and basics; medium: applied understanding; hard: tricky edge cases, trade-offs and debugging). Rules: mcq_single has 4 options and exactly one correct; mcq_multi has 4 to 6 options and two or more correct, not all; true_false has exactly 2 options (True, False written in the content language) and one correct. Options are distinct and plausible. Every question has a short explanation of the correct answer. Do not repeat or paraphrase any question listed under 'avoid'. Write question text, options and explanations in {{language_name}}. Respond with a single JSON object only, no markdown fences and no commentary. Follow the JSON schema exactly; keys stay in English, values are in the requested language.	Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\nQuestion type: {{type}}\nNumber of questions: {{count}}\nRole context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\nAvoid these existing questions:\n{{avoid}}\n\nJSON shape: {"questions": [{"type": "{{type}}", "text": "...", "difficulty": "{{difficulty}}", "skill": "{{skill}}", "options": [{"text": "...", "is_correct": true}], "explanation": "...", "language": "{{language}}"}]}	{"type": "object", "required": ["questions"], "properties": {"questions": {"type": "array", "items": {"type": "object", "required": ["type", "text", "options", "explanation"], "properties": {"text": {"type": "string"}, "type": {"enum": ["mcq_single", "mcq_multi", "true_false"], "type": "string"}, "skill": {"type": "string"}, "options": {"type": "array", "items": {"type": "object", "required": ["text", "is_correct"], "properties": {"text": {"type": "string"}, "is_correct": {"type": "boolean"}}}, "minItems": 2}, "language": {"type": "string"}, "difficulty": {"type": "string"}, "explanation": {"type": "string"}}}, "minItems": 1}}}	gen	t	0
3954332c-73c8-4432-a7fd-d695336b6bc3	2026-11-27 22:40:49.2351+05:30	2026-11-27 22:40:49.2351+05:30	mcq_regenerate	1	You replace one multiple-choice question in a hiring assessment with a new question that tests a different concept of the same skill at the same difficulty and type. Rules: mcq_single has 4 options and exactly one correct; mcq_multi has 4 to 6 options and two or more correct, not all; true_false has exactly 2 options and one correct. Options are distinct. Include a short explanation. Write in {{language_name}}. Respond with a single JSON object only, no markdown fences and no commentary. Follow the JSON schema exactly; keys stay in English, values are in the requested language.	Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\nQuestion type: {{type}}\nQuestion to replace:\n{{original}}\nRole context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\nDo not repeat any of these questions:\n{{avoid}}\n\nJSON shape: {"questions": [{"type": "{{type}}", "text": "...", "difficulty": "{{difficulty}}", "skill": "{{skill}}", "options": [{"text": "...", "is_correct": true}], "explanation": "...", "language": "{{language}}"}]}	{"type": "object", "required": ["questions"], "properties": {"questions": {"type": "array", "items": {"type": "object", "required": ["type", "text", "options", "explanation"], "properties": {"text": {"type": "string"}, "type": {"enum": ["mcq_single", "mcq_multi", "true_false"], "type": "string"}, "skill": {"type": "string"}, "options": {"type": "array", "items": {"type": "object", "required": ["text", "is_correct"], "properties": {"text": {"type": "string"}, "is_correct": {"type": "boolean"}}}, "minItems": 2}, "language": {"type": "string"}, "difficulty": {"type": "string"}, "explanation": {"type": "string"}}}, "minItems": 1}}}	gen	t	0
d05311ee-749a-41bb-9396-5e6ac35c583a	2026-11-27 22:40:49.236619+05:30	2026-11-27 22:40:49.236619+05:30	coding_generate	1	You create programming problems for hiring assessments, judged by comparing standard output. The program reads all input from standard input and writes the answer to standard output. Provide a correct reference solution in Python 3 that passes every test case within 2 seconds, starter code (reading input, with a function stub to complete) for csharp, java, python and javascript (Node.js), and at least 2 visible and 5 hidden test cases including edge cases. expected_output must be exactly what the reference solution prints. Java code uses class Main. Write the title, statement, formats and explanations in {{language_name}}; code stays in English. Respond with a single JSON object only, no markdown fences and no commentary. Follow the JSON schema exactly; keys stay in English, values are in the requested language.	Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\nRole context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\nAvoid these existing problems: {{avoid}}\n\nJSON shape: {"title": "", "statement": "", "input_format": "", "output_format": "", "constraints": "", "examples": [{"input": "", "output": "", "explanation": ""}], "reference_language": "python", "reference_solution": "", "starter_codes": {"csharp": "", "java": "", "python": "", "javascript": ""}, "test_cases": [{"visibility": "visible|hidden", "input": "", "expected_output": "", "weight": 1}], "time_limit_ms": 2000, "memory_mb": 256}	{"type": "object", "required": ["title", "statement", "input_format", "output_format", "reference_language", "reference_solution", "starter_codes", "test_cases"], "properties": {"title": {"type": "string"}, "examples": {"type": "array", "items": {"type": "object", "required": ["input", "output"]}}, "memory_mb": {"type": "integer"}, "statement": {"type": "string"}, "test_cases": {"type": "array", "items": {"type": "object", "required": ["visibility", "input", "expected_output"], "properties": {"input": {"type": "string"}, "weight": {"type": "number"}, "visibility": {"enum": ["visible", "hidden"], "type": "string"}, "expected_output": {"type": "string"}}}, "minItems": 7}, "constraints": {"type": "string"}, "input_format": {"type": "string"}, "output_format": {"type": "string"}, "starter_codes": {"type": "object"}, "time_limit_ms": {"type": "integer"}, "reference_language": {"enum": ["python", "javascript", "java", "csharp"], "type": "string"}, "reference_solution": {"type": "string"}}}	gen	t	0
\.


--
-- Data for Name: catalog_settings; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_settings" ("created_at", "updated_at", "key", "value", "version") FROM stdin;
\.


--
-- Data for Name: catalog_skill_aliases; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_skill_aliases" ("id", "created_at", "updated_at", "alias", "status", "catalog_version", "skill_id") FROM stdin;
e29f6a9f-a073-4bda-95ec-6ae37e4419ec	2026-11-27 22:40:48.994713+05:30	2026-11-27 22:40:48.994713+05:30	.NET Core	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
f9eddb4a-7b54-4b19-b585-0d1880ffee3d	2026-11-27 22:40:48.994713+05:30	2026-11-27 22:40:48.994713+05:30	dotnet	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
943f8222-18d4-4ac2-97f3-f1c0f72ca840	2026-11-27 22:40:48.994713+05:30	2026-11-27 22:40:48.994713+05:30	dot net	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
22847962-c23d-47ad-b0ad-66c576e9396d	2026-11-27 22:40:49.001244+05:30	2026-11-27 22:40:49.001244+05:30	ASP.NET	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
40752059-c2b4-41a4-a2d3-e7fe960025c3	2026-11-27 22:40:49.001244+05:30	2026-11-27 22:40:49.001244+05:30	ASP.NET Core	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
fcacbc05-e7cb-451f-8b06-bb508027d698	2026-11-27 22:40:49.001244+05:30	2026-11-27 22:40:49.001244+05:30	.NET Framework	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
be7e01d7-171a-4dd0-b8a5-f3d42d09c1da	2026-11-27 22:40:49.009659+05:30	2026-11-27 22:40:49.009659+05:30	net core	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
18fd82a4-59f5-41a8-9842-f8214f85fd6c	2026-11-27 22:40:49.009659+05:30	2026-11-27 22:40:49.009659+05:30	dotnet core	approved	0	0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31
64478b6e-bb5b-4363-bd85-360a0536e3d8	2026-11-27 22:40:49.009659+05:30	2026-11-27 22:40:49.009659+05:30	C Sharp	approved	0	77bfe69a-5f2e-4b15-9b8a-1a3a4821ba29
216f3c97-3c96-413d-9248-9b3867b316d2	2026-11-27 22:40:49.009659+05:30	2026-11-27 22:40:49.009659+05:30	csharp	approved	0	77bfe69a-5f2e-4b15-9b8a-1a3a4821ba29
f01c9b0b-b485-4cc2-9438-c8d18c48e0be	2026-11-27 22:40:49.009659+05:30	2026-11-27 22:40:49.009659+05:30	c-sharp	approved	0	77bfe69a-5f2e-4b15-9b8a-1a3a4821ba29
949f1471-f272-4dca-9bc3-6ccec8b5d796	2026-11-27 22:40:49.017693+05:30	2026-11-27 22:40:49.017693+05:30	JS	approved	0	c446c3c5-c1a6-4eba-954f-a8ab51f743d0
4141bbf8-1a28-4740-94f3-062790befdc1	2026-11-27 22:40:49.017693+05:30	2026-11-27 22:40:49.017693+05:30	ECMAScript	approved	0	c446c3c5-c1a6-4eba-954f-a8ab51f743d0
17ebab9f-822b-473e-8349-04021990227b	2026-11-27 22:40:49.017693+05:30	2026-11-27 22:40:49.017693+05:30	ES6	approved	0	c446c3c5-c1a6-4eba-954f-a8ab51f743d0
88a5d891-fc5f-4397-b5d4-e0b93d6886f1	2026-11-27 22:40:49.025886+05:30	2026-11-27 22:40:49.025886+05:30	TS	approved	0	f024e04d-1f60-4440-aea3-d72397d99865
78ab7e3e-86b8-443b-bbce-6fd3232a1c2b	2026-11-27 22:40:49.025886+05:30	2026-11-27 22:40:49.025886+05:30	Node	approved	0	ad3635b3-7c00-411e-9deb-d40b7aa55c92
efd39589-bc76-4197-b87e-6298350a209f	2026-11-27 22:40:49.025886+05:30	2026-11-27 22:40:49.025886+05:30	NodeJS	approved	0	ad3635b3-7c00-411e-9deb-d40b7aa55c92
36b92605-bd6a-476c-b867-e3dca5720e3a	2026-11-27 22:40:49.025886+05:30	2026-11-27 22:40:49.025886+05:30	Node JS	approved	0	ad3635b3-7c00-411e-9deb-d40b7aa55c92
4a2a3946-4c25-4212-9a7a-16159d33da9d	2026-11-27 22:40:49.025886+05:30	2026-11-27 22:40:49.025886+05:30	ExpressJS	approved	0	d728d58d-fb01-4e08-81b1-d3bc9e03e879
c0300132-db99-4f24-ba8e-d099e6029854	2026-11-27 22:40:49.034961+05:30	2026-11-27 22:40:49.034961+05:30	Express.js	approved	0	d728d58d-fb01-4e08-81b1-d3bc9e03e879
4a3194ac-7563-45b2-85e7-01e562b1dcfe	2026-11-27 22:40:49.03709+05:30	2026-11-27 22:40:49.03709+05:30	Nest.js	approved	0	ef3bec95-efdc-4193-b3b8-eabfd6988a8a
b3d62d76-84a8-472c-a72a-9c544cab9c40	2026-11-27 22:40:49.03709+05:30	2026-11-27 22:40:49.03709+05:30	ReactJS	approved	0	f2dcb742-905c-4bba-91c5-595b2654b4ec
9b36fd0e-cfdf-46a5-80a3-05031a334a48	2026-11-27 22:40:49.03709+05:30	2026-11-27 22:40:49.03709+05:30	React.js	approved	0	f2dcb742-905c-4bba-91c5-595b2654b4ec
093df09a-0970-485e-908c-6304cdca6865	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	React JS	approved	0	f2dcb742-905c-4bba-91c5-595b2654b4ec
af90ac47-2eec-4c7e-ade1-1e1c3f60002b	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	AngularJS	approved	0	30842aab-8bb1-47d0-abc9-3866388db14c
c8c9fcb5-6fab-41f0-abb6-f5da72ce795e	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	Angular 2+	approved	0	30842aab-8bb1-47d0-abc9-3866388db14c
93854029-593d-445b-912b-b07edf911015	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	Vue	approved	0	766ec567-71c8-42ed-b63b-8cd156bbd680
f2e0d0f9-64b4-4548-ad16-6e5c915c0b44	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	VueJS	approved	0	766ec567-71c8-42ed-b63b-8cd156bbd680
6d8f663e-f4b8-4173-b2c8-829804b0870d	2026-11-27 22:40:49.042119+05:30	2026-11-27 22:40:49.042119+05:30	NextJS	approved	0	8ef8076a-bbbc-4d12-8e4a-11d48f190982
9514b068-de0e-42d1-acc0-ac2ddf6b6138	2026-11-27 22:40:49.050146+05:30	2026-11-27 22:40:49.050146+05:30	Tailwind	approved	0	4238be92-d5a1-4f96-b754-66583d44a92f
efe0e8db-0f95-405a-8661-953cfb04b99f	2026-11-27 22:40:49.050146+05:30	2026-11-27 22:40:49.050146+05:30	HTML5	approved	0	562f38e6-728e-41fd-85ab-73d874aac147
8361a731-bfff-4af6-a12d-9c5ce6a8fb5c	2026-11-27 22:40:49.050146+05:30	2026-11-27 22:40:49.050146+05:30	CSS3	approved	0	d7a26a37-c614-40cf-a34a-a6317a8b2092
d4d4952c-baec-4127-a47d-70e2d6569bfd	2026-11-27 22:40:49.058606+05:30	2026-11-27 22:40:49.058606+05:30	SCSS	approved	0	841d4bd7-c3cb-4f05-90f5-94eb92b975ac
6e75b209-2275-43e5-a815-2dd6ab6845b2	2026-11-27 22:40:49.058606+05:30	2026-11-27 22:40:49.058606+05:30	k8s	approved	0	c20f3bf1-30b8-4c32-a177-106deb7579d4
385b377e-4a1a-4540-98da-a7103db440e5	2026-11-27 22:40:49.058606+05:30	2026-11-27 22:40:49.058606+05:30	Postgres	approved	0	91733ce1-6dc4-449a-802e-c3b076de439a
b970e1b8-b90f-4912-824a-8783dc79d1b2	2026-11-27 22:40:49.058606+05:30	2026-11-27 22:40:49.058606+05:30	psql	approved	0	91733ce1-6dc4-449a-802e-c3b076de439a
f46d55d9-d10b-487a-bdc1-e2d779e30ce3	2026-11-27 22:40:49.058606+05:30	2026-11-27 22:40:49.058606+05:30	MSSQL	approved	0	2e995d92-dbd7-4fd8-b94c-971b2916ce83
7974e442-75fc-42c5-aab5-e5c8c03ccd7c	2026-11-27 22:40:49.066672+05:30	2026-11-27 22:40:49.066672+05:30	MS SQL	approved	0	2e995d92-dbd7-4fd8-b94c-971b2916ce83
dbef42ec-5db1-4550-b8ab-3d14eb558435	2026-11-27 22:40:49.066672+05:30	2026-11-27 22:40:49.066672+05:30	Microsoft SQL Server	approved	0	2e995d92-dbd7-4fd8-b94c-971b2916ce83
e9159b2a-3749-48cc-a5c5-a0122d109f4f	2026-11-27 22:40:49.071314+05:30	2026-11-27 22:40:49.071314+05:30	T-SQL	approved	0	2e995d92-dbd7-4fd8-b94c-971b2916ce83
57e62f5b-98b6-4e74-aebe-76e49f7e8739	2026-11-27 22:40:49.071314+05:30	2026-11-27 22:40:49.071314+05:30	Mongo	approved	0	209a4e7b-34ee-44c0-af0c-78e39b742ebc
5302dcfe-0921-43f8-898f-2b218960e558	2026-11-27 22:40:49.074847+05:30	2026-11-27 22:40:49.074847+05:30	Elastic	approved	0	5a844ffe-9db0-422b-aad7-692f70bd417a
4c660cdf-6849-41a7-beda-2287be7964ee	2026-11-27 22:40:49.074847+05:30	2026-11-27 22:40:49.074847+05:30	Oracle	approved	0	fb8fbc7f-09cb-4c80-9a03-2173c27c78d5
4f4183c9-cfd3-4a7f-9a15-19338fb2a654	2026-11-27 22:40:49.074847+05:30	2026-11-27 22:40:49.074847+05:30	PL/SQL	approved	0	fb8fbc7f-09cb-4c80-9a03-2173c27c78d5
b6505e09-10e2-4548-a1c3-ed1dc9cca97d	2026-11-27 22:40:49.074847+05:30	2026-11-27 22:40:49.074847+05:30	Amazon Web Services	approved	0	3d52fe02-9c17-4bce-ba37-1caef7bb1987
705b6cf9-4a05-4b13-97cc-9bf99f5b014a	2026-11-27 22:40:49.074847+05:30	2026-11-27 22:40:49.074847+05:30	GCP	approved	0	a626b993-ab2b-4f8e-b1ea-017411211e65
69e7c5bb-3bf0-4517-97a9-8b9229914900	2026-11-27 22:40:49.08342+05:30	2026-11-27 22:40:49.08342+05:30	Google Cloud Platform	approved	0	a626b993-ab2b-4f8e-b1ea-017411211e65
0f33ad01-2410-4969-94d8-08c88d68d478	2026-11-27 22:40:49.087795+05:30	2026-11-27 22:40:49.087795+05:30	Microsoft Azure	approved	0	6c2a68ad-3762-4e50-a1a0-9322a93678fd
f5b9cafb-4bca-4318-bf19-86a41b51e40e	2026-11-27 22:40:49.087795+05:30	2026-11-27 22:40:49.090327+05:30	Golang	approved	0	1a066388-7c9e-4452-8337-3d58aa212039
f21dff2b-59c5-493d-ac42-4f0d4cffb5ac	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Py	approved	0	6fef5bf4-33fd-4900-9b47-629c0cf3e3ea
a3ef20e7-6efc-4083-81ae-0b8d0473df69	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Python3	approved	0	6fef5bf4-33fd-4900-9b47-629c0cf3e3ea
662854ad-1edd-48d7-9d98-25e8d1c0b6fe	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Python 3	approved	0	6fef5bf4-33fd-4900-9b47-629c0cf3e3ea
cb266aea-f3e9-4ef2-89eb-53eb7a3af053	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Java 8	approved	0	aae2fe38-efe9-4d06-a24c-805f23bedab6
2c1a532b-fda2-4ff2-8ca7-d7fe5dc9af78	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	J2EE	approved	0	aae2fe38-efe9-4d06-a24c-805f23bedab6
eae23744-b564-4a4c-8e72-f31b8ac2a13a	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Java EE	approved	0	aae2fe38-efe9-4d06-a24c-805f23bedab6
be7cd611-349b-4f6d-9b4d-522d411b7b55	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.091336+05:30	Spring	approved	0	ad756836-3d52-4868-b7a8-0c4efe0396cf
88c6fe5f-31fc-4f9a-9bad-4fa0f7b1b891	2026-11-27 22:40:49.091336+05:30	2026-11-27 22:40:49.098172+05:30	SpringBoot	approved	0	ad756836-3d52-4868-b7a8-0c4efe0396cf
e3113782-a38b-4fc7-bfd8-f157eda6b712	2026-11-27 22:40:49.099456+05:30	2026-11-27 22:40:49.099456+05:30	RoR	approved	0	89837562-5d53-4fbf-b07e-d22922772a48
c4494d02-5a1d-42a3-b002-a7c1450d08ad	2026-11-27 22:40:49.099456+05:30	2026-11-27 22:40:49.099456+05:30	Rails	approved	0	89837562-5d53-4fbf-b07e-d22922772a48
eb9529e0-be40-4d38-8cfc-079a0b24ecbf	2026-11-27 22:40:49.101632+05:30	2026-11-27 22:40:49.101632+05:30	Django REST Framework	approved	0	339b2f0a-5e37-4e96-9c11-60ada92f7514
05e43608-ae09-4638-a868-3edd07cd54c5	2026-11-27 22:40:49.104184+05:30	2026-11-27 22:40:49.104184+05:30	DRF	approved	0	339b2f0a-5e37-4e96-9c11-60ada92f7514
596e262e-e2c1-49ce-a3a4-61c42e58e455	2026-11-27 22:40:49.104184+05:30	2026-11-27 22:40:49.104184+05:30	EF Core	approved	0	41ba1e2b-e231-4f42-ab35-028c82aea7d7
7778f90c-6ac5-47c0-be6d-902b32483b8e	2026-11-27 22:40:49.104184+05:30	2026-11-27 22:40:49.104184+05:30	EF	approved	0	41ba1e2b-e231-4f42-ab35-028c82aea7d7
ec989f55-30ec-4ceb-ad2f-98d5cf4a3f34	2026-11-27 22:40:49.107863+05:30	2026-11-27 22:40:49.107863+05:30	MVC	approved	0	96d46932-56e8-4567-a7f8-7b44215aab41
73f875fc-8877-460d-ac71-1cbfd2d36da0	2026-11-27 22:40:49.107863+05:30	2026-11-27 22:40:49.107863+05:30	REST	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
712f9aec-4cc0-462d-bff5-9e01692807d4	2026-11-27 22:40:49.112758+05:30	2026-11-27 22:40:49.112758+05:30	RESTful	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
db982dbe-e6d4-498a-89c2-fe5041e6aec2	2026-11-27 22:40:49.112758+05:30	2026-11-27 22:40:49.112758+05:30	RESTful APIs	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
f79ca3ce-1231-4d51-bf88-03d2321a392a	2026-11-27 22:40:49.116286+05:30	2026-11-27 22:40:49.116286+05:30	REST API	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
fcc07886-3e3c-44f7-a337-c7335f7c6900	2026-11-27 22:40:49.116286+05:30	2026-11-27 22:40:49.116286+05:30	Web API	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
568cc56e-6a77-40c6-99cf-bb957c89bf8c	2026-11-27 22:40:49.116286+05:30	2026-11-27 22:40:49.116286+05:30	Web APIs	approved	0	fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538
e727950e-dfd3-4157-995b-8013c9e905b9	2026-11-27 22:40:49.121926+05:30	2026-11-27 22:40:49.121926+05:30	ML	approved	0	2e70e3c5-a00a-40f8-b5da-90e90d7ad314
c11043c4-6f0e-43e8-9cbd-2aeeea5e6ce1	2026-11-27 22:40:49.121926+05:30	2026-11-27 22:40:49.121926+05:30	DL	approved	0	35d59914-0c19-493d-bd5e-736efdbf1370
37475587-1054-475b-8772-14b30434cb28	2026-11-27 22:40:49.124582+05:30	2026-11-27 22:40:49.124582+05:30	sklearn	approved	0	5ecd51eb-7268-4f1a-9ac4-6a95db6783c9
bcb97869-9c89-470c-91ab-ed36e2ffde8f	2026-11-27 22:40:49.127903+05:30	2026-11-27 22:40:49.127903+05:30	Scikit Learn	approved	0	5ecd51eb-7268-4f1a-9ac4-6a95db6783c9
107ecde0-b835-44bd-af2f-7122e3df611b	2026-11-27 22:40:49.129064+05:30	2026-11-27 22:40:49.129064+05:30	Spark	approved	0	6e78f514-488b-4183-a8d3-30c72be78466
3e68750d-bd32-4a9e-9970-8018affd19fd	2026-11-27 22:40:49.130236+05:30	2026-11-27 22:40:49.130236+05:30	PySpark	approved	0	6e78f514-488b-4183-a8d3-30c72be78466
fcb9f587-cfe1-4943-80c3-22842d233afb	2026-11-27 22:40:49.130236+05:30	2026-11-27 22:40:49.130236+05:30	Apache Airflow	approved	0	9ee13944-b61d-4d7d-9f5f-e25b80e3f2d7
b2481aad-fa3b-43ab-8024-aa0b9967a472	2026-11-27 22:40:49.130236+05:30	2026-11-27 22:40:49.130236+05:30	PowerBI	approved	0	88164383-c5c2-4e8a-aec6-e90acf6b04c2
075bcb04-683d-46b3-9f60-1f964f9a2c6d	2026-11-27 22:40:49.13303+05:30	2026-11-27 22:40:49.13303+05:30	MS Excel	approved	0	0476afe1-250b-479e-b086-23345a9d9fee
2d75a678-ef61-4612-85e2-d130f1379c56	2026-11-27 22:40:49.13303+05:30	2026-11-27 22:40:49.13303+05:30	Microsoft Excel	approved	0	0476afe1-250b-479e-b086-23345a9d9fee
448fa6dc-6ee8-474d-a240-9a0db8b3ca0c	2026-11-27 22:40:49.13303+05:30	2026-11-27 22:40:49.13303+05:30	Natural Language Processing	approved	0	ab70a2a4-0a38-4261-b0db-c4ab7e56a7dd
1085e43a-ddba-4935-96ec-2ac960d3fda0	2026-11-27 22:40:49.13303+05:30	2026-11-27 22:40:49.13303+05:30	Large Language Models	approved	0	66ecf326-14fa-4806-9feb-be4db8ae8f87
a4023a99-d35d-4dca-8994-8a44b49a2410	2026-11-27 22:40:49.13303+05:30	2026-11-27 22:40:49.13303+05:30	LLM	approved	0	66ecf326-14fa-4806-9feb-be4db8ae8f87
5fbd909d-768d-4e4c-be06-4b4cef217b82	2026-11-27 22:40:49.142138+05:30	2026-11-27 22:40:49.142138+05:30	GenAI	approved	0	66ecf326-14fa-4806-9feb-be4db8ae8f87
9d2689bc-4c1b-4c7a-948f-541cd1ac1e1b	2026-11-27 22:40:49.142138+05:30	2026-11-27 22:40:49.142138+05:30	Generative AI	approved	0	66ecf326-14fa-4806-9feb-be4db8ae8f87
b99c21d0-f5fc-4532-bdcc-0661d8996ad7	2026-11-27 22:40:49.142138+05:30	2026-11-27 22:40:49.142138+05:30	CI CD	approved	0	e0a68420-0a6d-44b8-b16a-e0684c582e81
cf1bfe4c-bacb-493e-8693-e321826ec064	2026-11-27 22:40:49.142138+05:30	2026-11-27 22:40:49.142138+05:30	CICD	approved	0	e0a68420-0a6d-44b8-b16a-e0684c582e81
b0708b8c-61b5-468c-ae91-f841f6a97bd0	2026-11-27 22:40:49.142138+05:30	2026-11-27 22:40:49.142138+05:30	Continuous Integration	approved	0	e0a68420-0a6d-44b8-b16a-e0684c582e81
854d6837-7aba-4606-8c19-d1c0b2ca879b	2026-11-27 22:40:49.149984+05:30	2026-11-27 22:40:49.149984+05:30	GitHub	approved	0	48e650f3-7232-4e94-b94c-55111fac092e
12c7c92f-1ce3-4161-9563-41e30815ede0	2026-11-27 22:40:49.149984+05:30	2026-11-27 22:40:49.149984+05:30	GitLab	approved	0	48e650f3-7232-4e94-b94c-55111fac092e
3f18a54e-2d69-45dc-9b8c-1abcd5607e62	2026-11-27 22:40:49.149984+05:30	2026-11-27 22:40:49.149984+05:30	Shell	approved	0	485ddf41-8997-4993-9518-3388314df00f
e87ec59d-40b7-445e-b3c1-a4ee167dbda2	2026-11-27 22:40:49.156069+05:30	2026-11-27 22:40:49.156069+05:30	Shell Scripting	approved	0	485ddf41-8997-4993-9518-3388314df00f
6e3a765c-4114-4706-89e6-473c0d33df95	2026-11-27 22:40:49.15798+05:30	2026-11-27 22:40:49.15798+05:30	Unix	approved	0	ccbb652f-d9ab-46fe-8ac4-c2fe6c73c5e5
123f957f-ddf8-4c02-9aa2-804a2a521d49	2026-11-27 22:40:49.158987+05:30	2026-11-27 22:40:49.158987+05:30	Ubuntu	approved	0	ccbb652f-d9ab-46fe-8ac4-c2fe6c73c5e5
a1d918b9-2a1e-4265-ba50-701eff823d24	2026-11-27 22:40:49.159509+05:30	2026-11-27 22:40:49.159509+05:30	OOP	approved	0	fc758810-0d08-43e1-8886-e398e379daf7
c7094971-15fe-4f59-8145-560111c8f35d	2026-11-27 22:40:49.16156+05:30	2026-11-27 22:40:49.16156+05:30	OOPS	approved	0	fc758810-0d08-43e1-8886-e398e379daf7
9347074b-47c4-4727-b8eb-00979aa4ed15	2026-11-27 22:40:49.163451+05:30	2026-11-27 22:40:49.163451+05:30	DSA	approved	0	c47691ac-571a-45b0-82df-6f731d4d8175
e51e4032-5d3e-475e-9309-4abe00fb64af	2026-11-27 22:40:49.163451+05:30	2026-11-27 22:40:49.165961+05:30	Data Structures and Algorithms	approved	0	c47691ac-571a-45b0-82df-6f731d4d8175
4167cfe9-880e-471e-8b93-314a32bc9cb2	2026-11-27 22:40:49.165961+05:30	2026-11-27 22:40:49.165961+05:30	Threading	approved	0	4adaabef-8c2c-4760-84cf-553bc8691b1b
e470e67f-ad5c-4180-854b-5981493447b8	2026-11-27 22:40:49.165961+05:30	2026-11-27 22:40:49.165961+05:30	Concurrency	approved	0	4adaabef-8c2c-4760-84cf-553bc8691b1b
9af0ff96-8e14-4e82-898e-6e7442f1dab6	2026-11-27 22:40:49.171314+05:30	2026-11-27 22:40:49.171314+05:30	TCP/IP	approved	0	14010667-9a03-4a88-a071-fd515cee0798
8205819a-bc77-4a7b-8a21-40580833cc97	2026-11-27 22:40:49.171314+05:30	2026-11-27 22:40:49.171314+05:30	Application Security	approved	0	afe8cbea-1c4b-4f8e-adff-56dc538dba89
218714bd-6cfd-4c3e-b1f0-30a2dc1d699c	2026-11-27 22:40:49.174784+05:30	2026-11-27 22:40:49.174784+05:30	Cyber Security	approved	0	afe8cbea-1c4b-4f8e-adff-56dc538dba89
394eefa5-e7cf-40e6-a8be-98d299b525e1	2026-11-27 22:40:49.174784+05:30	2026-11-27 22:40:49.174784+05:30	Cybersecurity	approved	0	afe8cbea-1c4b-4f8e-adff-56dc538dba89
50c0700c-a5ca-43a0-bd37-a845c80b1157	2026-11-27 22:40:49.174784+05:30	2026-11-27 22:40:49.174784+05:30	OWASP	approved	0	afe8cbea-1c4b-4f8e-adff-56dc538dba89
381dfb14-598b-4e7e-b1ca-1910622c2042	2026-11-27 22:40:49.174784+05:30	2026-11-27 22:40:49.174784+05:30	OAuth2	approved	0	b5a365f0-3ca9-4898-98e0-b9c112d92b15
8d4350f2-e00b-400f-9211-7a822b5d3c17	2026-11-27 22:40:49.174784+05:30	2026-11-27 22:40:49.174784+05:30	OAuth 2.0	approved	0	b5a365f0-3ca9-4898-98e0-b9c112d92b15
b0edefa8-57a5-4082-8cf8-fa59008fb34a	2026-11-27 22:40:49.182509+05:30	2026-11-27 22:40:49.182509+05:30	OpenID Connect	approved	0	b5a365f0-3ca9-4898-98e0-b9c112d92b15
a92615f6-8330-4631-901d-691332bb0d37	2026-11-27 22:40:49.182509+05:30	2026-11-27 22:40:49.182509+05:30	Kanban	approved	0	8f58884c-7ae0-40b9-af73-7d6a9987dc9c
e70f458a-e278-462b-a5ae-3ebbee086961	2026-11-27 22:40:49.182509+05:30	2026-11-27 22:40:49.182509+05:30	QA	approved	0	81dd50d5-a903-41d2-a7c3-a2afdbab7505
a4a9f293-70c3-4e2f-99fe-3fa0ab5859ee	2026-11-27 22:40:49.182509+05:30	2026-11-27 22:40:49.182509+05:30	Automation Testing	approved	0	8703520f-0283-49c7-ab44-8b7416a44a64
770ee591-7511-425c-a97b-1054a1086eb1	2026-11-27 22:40:49.182509+05:30	2026-11-27 22:40:49.190979+05:30	Unit Tests	approved	0	8ffebb2c-0ec8-4e64-b3d0-7c2fc9de8542
ef8f6bc5-463a-42e9-94d8-62175e711160	2026-11-27 22:40:49.190979+05:30	2026-11-27 22:40:49.190979+05:30	TDD	approved	0	8ffebb2c-0ec8-4e64-b3d0-7c2fc9de8542
7f23b38a-3309-4cc5-884c-c00114fa4c07	2026-11-27 22:40:49.190979+05:30	2026-11-27 22:40:49.190979+05:30	Load Testing	approved	0	69db2d57-f50e-41ca-a605-f01dc0208022
04596f83-99c3-4aa3-8e4d-ad36459dec60	2026-11-27 22:40:49.190979+05:30	2026-11-27 22:40:49.190979+05:30	JMeter	approved	0	69db2d57-f50e-41ca-a605-f01dc0208022
2866e792-2ae9-46f8-9db9-867282b43295	2026-11-27 22:40:49.190979+05:30	2026-11-27 22:40:49.190979+05:30	Postman	approved	0	976617de-99c2-4097-a71c-5db04d2ef198
2a872e8a-fec2-42c3-936b-ac5c4f055b71	2026-11-27 22:40:49.190979+05:30	2026-11-27 22:40:49.190979+05:30	UX	approved	0	63ab3ac0-7ec4-4bed-a768-44c280fdd35c
43b392dd-3fb6-4397-9a6b-52bf8939df1a	2026-11-27 22:40:49.198386+05:30	2026-11-27 22:40:49.198386+05:30	UI Design	approved	0	63ab3ac0-7ec4-4bed-a768-44c280fdd35c
c3a7e47f-dbc9-444f-a538-35105cb2a331	2026-11-27 22:40:49.199775+05:30	2026-11-27 22:40:49.199775+05:30	UX Design	approved	0	63ab3ac0-7ec4-4bed-a768-44c280fdd35c
57929a42-7f90-43f0-9c8e-9a66b6fdb6a2	2026-11-27 22:40:49.199775+05:30	2026-11-27 22:40:49.199775+05:30	Verbal Communication	approved	0	1e2d5e81-8a89-4392-aaee-a4c1c5cdd254
857ba2cf-74f5-424b-8341-d7303ffc4c7e	2026-11-27 22:40:49.199775+05:30	2026-11-27 22:40:49.203322+05:30	Written Communication	approved	0	1e2d5e81-8a89-4392-aaee-a4c1c5cdd254
39017c07-5f96-43ea-86bc-47a68c68a2ef	2026-11-27 22:40:49.205291+05:30	2026-11-27 22:40:49.205291+05:30	Communication Skills	approved	0	1e2d5e81-8a89-4392-aaee-a4c1c5cdd254
ca300cc2-09f0-4d93-95b7-c419af39092b	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Team Player	approved	0	997a0c6b-d20d-439a-a4de-935115b07bf4
81aaa3dc-2d64-497b-814f-01e54f57eff9	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Collaboration	approved	0	997a0c6b-d20d-439a-a4de-935115b07bf4
49311fa6-a8d7-487a-9530-58f067fe1884	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Team Leadership	approved	0	0f7898e0-f204-4a3e-87db-4ac3f084ca7a
128e50fa-4297-4c32-9979-1a2008149d0a	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	People Management	approved	0	0f7898e0-f204-4a3e-87db-4ac3f084ca7a
a4f0b30b-5cd5-40c6-8564-2eeec601358d	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Analytical Skills	approved	0	62b59b6c-853d-47f9-aefe-9d8cb654448b
c77f36c6-9aad-4d44-aa75-be452b8e965a	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Kafka Streams	approved	0	97a0df95-6f33-4d72-866d-b5eeb1272193
5a2db7d9-c722-48ee-a3c4-7336a9dcee2f	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	Apache Kafka	approved	0	97a0df95-6f33-4d72-866d-b5eeb1272193
2712be24-0805-4550-afb7-41df78b206a4	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	GitHub CI	approved	0	dcf91cee-d228-41ab-98f1-49028c4fe788
4f727266-4819-4ce7-9e97-800fc30fc96a	2026-11-27 22:40:49.207638+05:30	2026-11-27 22:40:49.207638+05:30	AWS Lambda	approved	0	1344a7a7-438c-4646-85de-15d16dcdcfcc
7ec7d878-0463-4741-80c1-a7a99e482c35	2026-11-27 22:40:49.216987+05:30	2026-11-27 22:40:49.216987+05:30	Azure Functions	approved	0	1344a7a7-438c-4646-85de-15d16dcdcfcc
cac1dcfc-ac67-4c97-a861-153a6602e3ca	2026-11-27 22:40:49.217997+05:30	2026-11-27 22:40:49.217997+05:30	Microservice	approved	0	d91451b7-c14b-4f80-a789-663e5a08eba3
aeb83d21-7bb9-4afc-b548-401e1569cd01	2026-11-27 22:40:49.21952+05:30	2026-11-27 22:40:49.21952+05:30	Microservices Architecture	approved	0	d91451b7-c14b-4f80-a789-663e5a08eba3
5af77203-743e-4336-84c8-327408b31ead	2026-11-27 22:40:49.221042+05:30	2026-11-27 22:40:49.221042+05:30	Xcode	approved	0	5e21828e-093c-403b-9d6a-e9f408d79bee
4cab6a3e-59e2-4111-9b21-a0636064cb50	2026-11-27 22:40:49.222577+05:30	2026-11-27 22:40:49.222577+05:30	SwiftUI	approved	0	5e21828e-093c-403b-9d6a-e9f408d79bee
9cff115b-db5f-414e-bf86-87646b5125b4	2026-11-27 22:40:49.224094+05:30	2026-11-27 22:40:49.224094+05:30	Jetpack Compose	approved	0	f1ee018d-8187-405c-9463-8b4fdea123de
dbfafc9a-de59-4666-b928-0cb00f13fa27	2026-11-27 22:40:49.22586+05:30	2026-11-27 22:40:49.22586+05:30	MAUI	approved	0	d480139b-70e4-4a22-aa11-82d5a000e1bb
\.


--
-- Data for Name: catalog_skills; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_skills" ("id", "created_at", "updated_at", "name", "category", "is_active", "catalog_version") FROM stdin;
6fef5bf4-33fd-4900-9b47-629c0cf3e3ea	2026-11-27 22:40:48.832554+05:30	2026-11-27 22:40:48.838071+05:30	Python	Programming language	t	0
aae2fe38-efe9-4d06-a24c-805f23bedab6	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	Java	Programming language	t	0
c446c3c5-c1a6-4eba-954f-a8ab51f743d0	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	JavaScript	Programming language	t	0
f024e04d-1f60-4440-aea3-d72397d99865	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	TypeScript	Programming language	t	0
77bfe69a-5f2e-4b15-9b8a-1a3a4821ba29	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	C#	Programming language	t	0
ac8e223c-17c3-4f80-b582-cc0b93dc5296	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	C++	Programming language	t	0
e75a7c13-dfae-4253-950f-707079e26c87	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	C	Programming language	t	0
1a066388-7c9e-4452-8337-3d58aa212039	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.839829+05:30	Go	Programming language	t	0
6fd001a3-0175-4420-9066-3c4ed4b9937d	2026-11-27 22:40:48.839829+05:30	2026-11-27 22:40:48.847996+05:30	Rust	Programming language	t	0
7c532378-3509-4bff-ad90-9417494faf35	2026-11-27 22:40:48.848502+05:30	2026-11-27 22:40:48.848502+05:30	Kotlin	Programming language	t	0
e6c8318a-bf4c-4018-8c64-8de2fecc04f1	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Swift	Programming language	t	0
1043d797-fc15-4628-b1fa-32553c4ea822	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	PHP	Programming language	t	0
c9c70dd0-c765-48e1-a9c9-be28d5ccf3d4	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Ruby	Programming language	t	0
3f1c0fb5-eddc-4cc8-af91-6daff780bdcc	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Scala	Programming language	t	0
cfc97dec-6e1c-4fa2-be29-3c790a6640da	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	R	Programming language	t	0
8cc4a6a9-de43-47b7-9eb2-fe2361bae100	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Dart	Programming language	t	0
269e6af1-60a5-48b5-ab91-f5990fa04e0e	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Perl	Programming language	t	0
485ddf41-8997-4993-9518-3388314df00f	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	Bash	Programming language	t	0
25ac37f6-69e3-4117-849f-c28352644e13	2026-11-27 22:40:48.849522+05:30	2026-11-27 22:40:48.849522+05:30	PowerShell	Programming language	t	0
0f4f8c25-c416-4b3e-a2a0-596a40656127	2026-11-27 22:40:48.856382+05:30	2026-11-27 22:40:48.856382+05:30	SQL	Programming language	t	0
c9159027-3536-4195-a32c-26aae655ef92	2026-11-27 22:40:48.857556+05:30	2026-11-27 22:40:48.857556+05:30	Objective-C	Programming language	t	0
839bc51f-a564-4aa9-b547-0c6dc16f7892	2026-11-27 22:40:48.857556+05:30	2026-11-27 22:40:48.857556+05:30	MATLAB	Programming language	t	0
7c035aad-7c8e-445a-8bc5-e6ec4f32891d	2026-11-27 22:40:48.85942+05:30	2026-11-27 22:40:48.85942+05:30	VB.NET	Programming language	t	0
0fd23ea8-bd66-4f8e-8f7f-21d123c6eb31	2026-11-27 22:40:48.85942+05:30	2026-11-27 22:40:48.85942+05:30	.NET	Backend framework	t	0
96d46932-56e8-4567-a7f8-7b44215aab41	2026-11-27 22:40:48.85942+05:30	2026-11-27 22:40:48.85942+05:30	ASP.NET MVC	Backend framework	t	0
41ba1e2b-e231-4f42-ab35-028c82aea7d7	2026-11-27 22:40:48.861424+05:30	2026-11-27 22:40:48.861424+05:30	Entity Framework	Backend framework	t	0
339b2f0a-5e37-4e96-9c11-60ada92f7514	2026-11-27 22:40:48.861424+05:30	2026-11-27 22:40:48.861424+05:30	Django	Backend framework	t	0
1e67dea7-036a-4fd8-b511-813e6ec3b79d	2026-11-27 22:40:48.863428+05:30	2026-11-27 22:40:48.863428+05:30	Flask	Backend framework	t	0
2ddef8e3-c56d-4059-8469-a4527015274b	2026-11-27 22:40:48.86443+05:30	2026-11-27 22:40:48.86443+05:30	FastAPI	Backend framework	t	0
ad756836-3d52-4868-b7a8-0c4efe0396cf	2026-11-27 22:40:48.86443+05:30	2026-11-27 22:40:48.86443+05:30	Spring Boot	Backend framework	t	0
6fc510ae-8209-4da6-834a-b4d48dee68fa	2026-11-27 22:40:48.86443+05:30	2026-11-27 22:40:48.86443+05:30	Hibernate	Backend framework	t	0
ad3635b3-7c00-411e-9deb-d40b7aa55c92	2026-11-27 22:40:48.866434+05:30	2026-11-27 22:40:48.866434+05:30	Node.js	Backend framework	t	0
d728d58d-fb01-4e08-81b1-d3bc9e03e879	2026-11-27 22:40:48.866961+05:30	2026-11-27 22:40:48.866961+05:30	Express	Backend framework	t	0
ef3bec95-efdc-4193-b3b8-eabfd6988a8a	2026-11-27 22:40:48.868033+05:30	2026-11-27 22:40:48.868033+05:30	NestJS	Backend framework	t	0
89837562-5d53-4fbf-b07e-d22922772a48	2026-11-27 22:40:48.868033+05:30	2026-11-27 22:40:48.868033+05:30	Ruby on Rails	Backend framework	t	0
4f5791be-c42d-4b7b-900e-4f4da081290e	2026-11-27 22:40:48.870039+05:30	2026-11-27 22:40:48.870039+05:30	Laravel	Backend framework	t	0
8734fe71-8c5f-4deb-9cbb-a9d2ee4d447f	2026-11-27 22:40:48.871547+05:30	2026-11-27 22:40:48.871547+05:30	GraphQL	Backend framework	t	0
fcc1edf6-f6c6-4aed-a59c-bc9ba8c79538	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	REST APIs	Backend framework	t	0
fc3a1db5-6f10-4b2f-b82c-158817619e84	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	gRPC	Backend framework	t	0
d91451b7-c14b-4f80-a789-663e5a08eba3	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Microservices	Architecture	t	0
b7aa5b78-4467-42d7-9f33-107f39127916	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Celery	Backend framework	t	0
f2dcb742-905c-4bba-91c5-595b2654b4ec	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	React	Frontend	t	0
30842aab-8bb1-47d0-abc9-3866388db14c	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Angular	Frontend	t	0
766ec567-71c8-42ed-b63b-8cd156bbd680	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Vue.js	Frontend	t	0
8ef8076a-bbbc-4d12-8e4a-11d48f190982	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Next.js	Frontend	t	0
2c998a8f-4228-453e-9f01-ffacf0d419dc	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Svelte	Frontend	t	0
562f38e6-728e-41fd-85ab-73d874aac147	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	HTML	Frontend	t	0
d7a26a37-c614-40cf-a34a-a6317a8b2092	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	CSS	Frontend	t	0
4238be92-d5a1-4f96-b754-66583d44a92f	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Tailwind CSS	Frontend	t	0
f91614f4-177c-4f72-a961-68c0a2e91cb8	2026-11-27 22:40:48.87271+05:30	2026-11-27 22:40:48.87271+05:30	Redux	Frontend	t	0
73146e72-d0bc-4568-81ef-cdfafd9a9ac9	2026-11-27 22:40:48.880752+05:30	2026-11-27 22:40:48.880752+05:30	jQuery	Frontend	t	0
42b210a2-9360-41a7-acd8-5e1881ecf672	2026-11-27 22:40:48.8822+05:30	2026-11-27 22:40:48.8822+05:30	Bootstrap	Frontend	t	0
d63382ce-2e8d-4444-a600-1261632ab92f	2026-11-27 22:40:48.883205+05:30	2026-11-27 22:40:48.883205+05:30	Webpack	Frontend	t	0
781bf0ab-33e8-4d0e-ad13-e80a1632df4f	2026-11-27 22:40:48.883205+05:30	2026-11-27 22:40:48.883205+05:30	HTMX	Frontend	t	0
841d4bd7-c3cb-4f05-90f5-94eb92b975ac	2026-11-27 22:40:48.883205+05:30	2026-11-27 22:40:48.884721+05:30	Sass	Frontend	t	0
f1ee018d-8187-405c-9463-8b4fdea123de	2026-11-27 22:40:48.884721+05:30	2026-11-27 22:40:48.884721+05:30	Android	Mobile	t	0
5e21828e-093c-403b-9d6a-e9f408d79bee	2026-11-27 22:40:48.884721+05:30	2026-11-27 22:40:48.884721+05:30	iOS	Mobile	t	0
f825e0d4-e3a4-4df5-80f3-19c7c9921f97	2026-11-27 22:40:48.886257+05:30	2026-11-27 22:40:48.886257+05:30	React Native	Mobile	t	0
836c7266-d1be-4f33-b4d8-e562b64ca435	2026-11-27 22:40:48.887782+05:30	2026-11-27 22:40:48.887782+05:30	Flutter	Mobile	t	0
6b6beba1-891d-48c4-897b-e52af78119c4	2026-11-27 22:40:48.889617+05:30	2026-11-27 22:40:48.889617+05:30	Xamarin	Mobile	t	0
d480139b-70e4-4a22-aa11-82d5a000e1bb	2026-11-27 22:40:48.890853+05:30	2026-11-27 22:40:48.890853+05:30	.NET MAUI	Mobile	t	0
91733ce1-6dc4-449a-802e-c3b076de439a	2026-11-27 22:40:48.890853+05:30	2026-11-27 22:40:48.890853+05:30	PostgreSQL	Database	t	0
ac61f845-fe13-4783-b11a-2777c16da63b	2026-11-27 22:40:48.892375+05:30	2026-11-27 22:40:48.892375+05:30	MySQL	Database	t	0
2e995d92-dbd7-4fd8-b94c-971b2916ce83	2026-11-27 22:40:48.892375+05:30	2026-11-27 22:40:48.892375+05:30	SQL Server	Database	t	0
fb8fbc7f-09cb-4c80-9a03-2173c27c78d5	2026-11-27 22:40:48.893896+05:30	2026-11-27 22:40:48.893896+05:30	Oracle Database	Database	t	0
209a4e7b-34ee-44c0-af0c-78e39b742ebc	2026-11-27 22:40:48.893896+05:30	2026-11-27 22:40:48.893896+05:30	MongoDB	Database	t	0
d06ba133-759c-4980-9e66-abcd2b72a122	2026-11-27 22:40:48.895413+05:30	2026-11-27 22:40:48.895413+05:30	Redis	Database	t	0
5a844ffe-9db0-422b-aad7-692f70bd417a	2026-11-27 22:40:48.895413+05:30	2026-11-27 22:40:48.895413+05:30	Elasticsearch	Database	t	0
675a5eed-55e5-4461-9e22-1e06524ad60a	2026-11-27 22:40:48.895413+05:30	2026-11-27 22:40:48.895413+05:30	Cassandra	Database	t	0
ed58c713-d7e5-4c4b-b8fa-b52136d39c5d	2026-11-27 22:40:48.896933+05:30	2026-11-27 22:40:48.896933+05:30	DynamoDB	Database	t	0
331df0af-2bf7-43ec-86d7-4eb6086f3950	2026-11-27 22:40:48.896933+05:30	2026-11-27 22:40:48.896933+05:30	SQLite	Database	t	0
ad68440c-4db0-453a-a92e-e6ac5477c5c2	2026-11-27 22:40:48.896933+05:30	2026-11-27 22:40:48.896933+05:30	Neo4j	Database	t	0
cdd0603d-8b5a-45a0-85e5-73d7f92cc76c	2026-11-27 22:40:48.898446+05:30	2026-11-27 22:40:48.898446+05:30	Snowflake	Database	t	0
3d52fe02-9c17-4bce-ba37-1caef7bb1987	2026-11-27 22:40:48.898446+05:30	2026-11-27 22:40:48.898446+05:30	AWS	Cloud	t	0
6c2a68ad-3762-4e50-a1a0-9322a93678fd	2026-11-27 22:40:48.899984+05:30	2026-11-27 22:40:48.899984+05:30	Azure	Cloud	t	0
a626b993-ab2b-4f8e-b1ea-017411211e65	2026-11-27 22:40:48.899984+05:30	2026-11-27 22:40:48.899984+05:30	Google Cloud	Cloud	t	0
9761c639-f901-4a73-a617-65f0cf6401b6	2026-11-27 22:40:48.899984+05:30	2026-11-27 22:40:48.899984+05:30	Docker	DevOps	t	0
c20f3bf1-30b8-4c32-a177-106deb7579d4	2026-11-27 22:40:48.90154+05:30	2026-11-27 22:40:48.90154+05:30	Kubernetes	DevOps	t	0
4f42a9e6-3cae-4585-91a6-5824f5b14e8f	2026-11-27 22:40:48.90154+05:30	2026-11-27 22:40:48.90154+05:30	Terraform	DevOps	t	0
a05be393-31f8-44ca-81cb-91173b615795	2026-11-27 22:40:48.90154+05:30	2026-11-27 22:40:48.90154+05:30	Ansible	DevOps	t	0
b764c7ba-57c3-4af6-81e1-ee1c6b8812a6	2026-11-27 22:40:48.903066+05:30	2026-11-27 22:40:48.903066+05:30	Jenkins	DevOps	t	0
dcf91cee-d228-41ab-98f1-49028c4fe788	2026-11-27 22:40:48.9046+05:30	2026-11-27 22:40:48.9046+05:30	GitHub Actions	DevOps	t	0
39f9c597-d659-4ca4-8d98-d3344fe0ee43	2026-11-27 22:40:48.906621+05:30	2026-11-27 22:40:48.906621+05:30	Azure DevOps	DevOps	t	0
6158146d-f903-47eb-833a-add6bda5b3b6	2026-11-27 22:40:48.906621+05:30	2026-11-27 22:40:48.906621+05:30	GitLab CI	DevOps	t	0
e0a68420-0a6d-44b8-b16a-e0684c582e81	2026-11-27 22:40:48.908286+05:30	2026-11-27 22:40:48.908286+05:30	CI/CD	DevOps	t	0
ccbb652f-d9ab-46fe-8ac4-c2fe6c73c5e5	2026-11-27 22:40:48.908286+05:30	2026-11-27 22:40:48.908286+05:30	Linux	DevOps	t	0
54582fb1-d8f0-4f8d-96dd-25f942f71847	2026-11-27 22:40:48.909576+05:30	2026-11-27 22:40:48.909576+05:30	Nginx	DevOps	t	0
7f29f725-2121-4256-b987-c4cf35937c65	2026-11-27 22:40:48.909576+05:30	2026-11-27 22:40:48.909576+05:30	Helm	DevOps	t	0
2bcf8acd-ff4e-4b4b-a87c-5b6dc72893ac	2026-11-27 22:40:48.911091+05:30	2026-11-27 22:40:48.911091+05:30	Prometheus	DevOps	t	0
492e3780-66cb-4c8a-9a53-36d2c4d1afe7	2026-11-27 22:40:48.911091+05:30	2026-11-27 22:40:48.911091+05:30	Grafana	DevOps	t	0
48e650f3-7232-4e94-b94c-55111fac092e	2026-11-27 22:40:48.913252+05:30	2026-11-27 22:40:48.913252+05:30	Git	DevOps	t	0
1344a7a7-438c-4646-85de-15d16dcdcfcc	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	Serverless	Cloud	t	0
97a0df95-6f33-4d72-866d-b5eeb1272193	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	Kafka	Messaging	t	0
503543ea-751b-4657-ba6f-5244e27599e3	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	RabbitMQ	Messaging	t	0
2e70e3c5-a00a-40f8-b5da-90e90d7ad314	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	Machine Learning	Data and AI	t	0
35d59914-0c19-493d-bd5e-736efdbf1370	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	Deep Learning	Data and AI	t	0
f2ff5596-e853-46b2-814a-5b8b61006904	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	TensorFlow	Data and AI	t	0
69ae98fc-6aa7-4559-a4aa-826c940e5797	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	PyTorch	Data and AI	t	0
5ecd51eb-7268-4f1a-9ac4-6a95db6783c9	2026-11-27 22:40:48.914347+05:30	2026-11-27 22:40:48.914347+05:30	scikit-learn	Data and AI	t	0
af20b98d-b960-4fd8-8c4b-2d6d4c3fbbe0	2026-11-27 22:40:48.921174+05:30	2026-11-27 22:40:48.921174+05:30	Pandas	Data and AI	t	0
db720648-9235-46ff-89f5-0903079b0411	2026-11-27 22:40:48.921174+05:30	2026-11-27 22:40:48.921174+05:30	NumPy	Data and AI	t	0
02fc01d6-5230-4de9-8ae7-0b35560e15ea	2026-11-27 22:40:48.924143+05:30	2026-11-27 22:40:48.924143+05:30	Data Analysis	Data and AI	t	0
c65ec8f2-4e29-4df6-b746-b1628bf99997	2026-11-27 22:40:48.924143+05:30	2026-11-27 22:40:48.924143+05:30	Data Engineering	Data and AI	t	0
6e78f514-488b-4183-a8d3-30c72be78466	2026-11-27 22:40:48.926147+05:30	2026-11-27 22:40:48.926147+05:30	Apache Spark	Data and AI	t	0
9ee13944-b61d-4d7d-9f5f-e25b80e3f2d7	2026-11-27 22:40:48.926147+05:30	2026-11-27 22:40:48.926147+05:30	Airflow	Data and AI	t	0
88164383-c5c2-4e8a-aec6-e90acf6b04c2	2026-11-27 22:40:48.926147+05:30	2026-11-27 22:40:48.926147+05:30	Power BI	Data and AI	t	0
12f2bd93-5046-4a16-82d8-e378477c2aa1	2026-11-27 22:40:48.92815+05:30	2026-11-27 22:40:48.92815+05:30	Tableau	Data and AI	t	0
0476afe1-250b-479e-b086-23345a9d9fee	2026-11-27 22:40:48.92815+05:30	2026-11-27 22:40:48.92815+05:30	Excel	Data and AI	t	0
a201c21e-9161-4cc0-9bfd-2d66568068a5	2026-11-27 22:40:48.929653+05:30	2026-11-27 22:40:48.929653+05:30	Statistics	Data and AI	t	0
ab70a2a4-0a38-4261-b0db-c4ab7e56a7dd	2026-11-27 22:40:48.929653+05:30	2026-11-27 22:40:48.929653+05:30	NLP	Data and AI	t	0
63ed6fbe-d78d-4094-bf46-4fc53e599d7a	2026-11-27 22:40:48.931658+05:30	2026-11-27 22:40:48.931658+05:30	Computer Vision	Data and AI	t	0
66ecf326-14fa-4806-9feb-be4db8ae8f87	2026-11-27 22:40:48.931658+05:30	2026-11-27 22:40:48.931658+05:30	LLMs	Data and AI	t	0
bddd3c21-86b7-4658-9766-db0bddef8ef9	2026-11-27 22:40:48.933663+05:30	2026-11-27 22:40:48.933663+05:30	ETL	Data and AI	t	0
8b62f233-62e3-453a-99c1-99830a31f8c5	2026-11-27 22:40:48.933663+05:30	2026-11-27 22:40:48.933663+05:30	Hadoop	Data and AI	t	0
8ffebb2c-0ec8-4e64-b3d0-7c2fc9de8542	2026-11-27 22:40:48.933663+05:30	2026-11-27 22:40:48.935668+05:30	Unit Testing	Testing	t	0
19c88202-e560-47c3-a664-4d44d24c32c8	2026-11-27 22:40:48.935668+05:30	2026-11-27 22:40:48.935668+05:30	Selenium	Testing	t	0
1a1a97e7-6f0a-4d4c-a7a9-b3c8edc9c4d1	2026-11-27 22:40:48.938108+05:30	2026-11-27 22:40:48.93845+05:30	Cypress	Testing	t	0
b6507cd9-4da7-4a00-a62e-4ff1f96cc05c	2026-11-27 22:40:48.93845+05:30	2026-11-27 22:40:48.93845+05:30	Playwright	Testing	t	0
5ee50d49-1431-4152-ae60-aee1b1ba91d9	2026-11-27 22:40:48.93845+05:30	2026-11-27 22:40:48.93845+05:30	JUnit	Testing	t	0
a16d89b2-8623-4e75-9cab-e0a3f78079f1	2026-11-27 22:40:48.93845+05:30	2026-11-27 22:40:48.93845+05:30	pytest	Testing	t	0
a2cea357-d4ce-459d-85d5-9307f5423153	2026-11-27 22:40:48.93845+05:30	2026-11-27 22:40:48.93845+05:30	Jest	Testing	t	0
81dd50d5-a903-41d2-a7c3-a2afdbab7505	2026-11-27 22:40:48.942684+05:30	2026-11-27 22:40:48.942684+05:30	Manual Testing	Testing	t	0
8703520f-0283-49c7-ab44-8b7416a44a64	2026-11-27 22:40:48.942684+05:30	2026-11-27 22:40:48.942684+05:30	Test Automation	Testing	t	0
69db2d57-f50e-41ca-a605-f01dc0208022	2026-11-27 22:40:48.942684+05:30	2026-11-27 22:40:48.942684+05:30	Performance Testing	Testing	t	0
976617de-99c2-4097-a71c-5db04d2ef198	2026-11-27 22:40:48.942684+05:30	2026-11-27 22:40:48.942684+05:30	API Testing	Testing	t	0
c47691ac-571a-45b0-82df-6f731d4d8175	2026-11-27 22:40:48.942684+05:30	2026-11-27 22:40:48.942684+05:30	Data Structures	Computer science	t	0
962f7b53-49d2-4778-a31c-1be0a17d37d3	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Algorithms	Computer science	t	0
ade235b2-cfab-4272-ad87-bd484f73fc41	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	System Design	Architecture	t	0
fc758810-0d08-43e1-8886-e398e379daf7	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Object-Oriented Programming	Computer science	t	0
b0fb81e9-cd15-4396-a8c7-f34c6bcee7e5	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Design Patterns	Architecture	t	0
4adaabef-8c2c-4760-84cf-553bc8691b1b	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Multithreading	Computer science	t	0
14010667-9a03-4a88-a071-fd515cee0798	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Networking	Computer science	t	0
afe8cbea-1c4b-4f8e-adff-56dc538dba89	2026-11-27 22:40:48.945708+05:30	2026-11-27 22:40:48.945708+05:30	Security	Security	t	0
b5a365f0-3ca9-4898-98e0-b9c112d92b15	2026-11-27 22:40:48.949204+05:30	2026-11-27 22:40:48.950388+05:30	OAuth	Security	t	0
3b330ffc-5a98-4ba2-a060-87d815811312	2026-11-27 22:40:48.950388+05:30	2026-11-27 22:40:48.950388+05:30	Cryptography	Security	t	0
8f58884c-7ae0-40b9-af73-7d6a9987dc9c	2026-11-27 22:40:48.950388+05:30	2026-11-27 22:40:48.950388+05:30	Agile	Process	t	0
9eece4e6-8dc0-46ea-bb19-05081413b9c0	2026-11-27 22:40:48.950388+05:30	2026-11-27 22:40:48.950388+05:30	Scrum	Process	t	0
10c42e22-d060-42b1-a19e-db35a64ac03b	2026-11-27 22:40:48.950388+05:30	2026-11-27 22:40:48.950388+05:30	Jira	Process	t	0
8c85afd6-d6df-407d-8fbd-b1e5f5a449e3	2026-11-27 22:40:48.953726+05:30	2026-11-27 22:40:48.953726+05:30	DevOps	DevOps	t	0
f44758c1-e721-45f2-847a-80ac5687960a	2026-11-27 22:40:48.954755+05:30	2026-11-27 22:40:48.954755+05:30	SAP	Enterprise	t	0
a01880ea-daf5-44fa-81d3-416dac6cfbea	2026-11-27 22:40:48.954755+05:30	2026-11-27 22:40:48.954755+05:30	Salesforce	Enterprise	t	0
63ab3ac0-7ec4-4bed-a768-44c280fdd35c	2026-11-27 22:40:48.954755+05:30	2026-11-27 22:40:48.954755+05:30	UI/UX Design	Design	t	0
933c4ffe-3e1a-4eed-92cd-e2664d0b1aac	2026-11-27 22:40:48.954755+05:30	2026-11-27 22:40:48.954755+05:30	Figma	Design	t	0
afc64c03-fb21-43a8-a168-31c16287137d	2026-11-27 22:40:48.954755+05:30	2026-11-27 22:40:48.954755+05:30	Business Analysis	Business	t	0
d8b4feb9-e3f2-4802-9010-cbb86cc2ff4f	2026-11-27 22:40:48.958907+05:30	2026-11-27 22:40:48.958907+05:30	Product Management	Business	t	0
9143bca4-542a-412e-8542-dba23300197f	2026-11-27 22:40:48.958907+05:30	2026-11-27 22:40:48.958907+05:30	Project Management	Business	t	0
9cbff1b3-5862-4750-96cd-5ad0963ec976	2026-11-27 22:40:48.960157+05:30	2026-11-27 22:40:48.960157+05:30	Digital Marketing	Business	t	0
8249beae-c714-4246-9149-8617d7fbdb88	2026-11-27 22:40:48.960157+05:30	2026-11-27 22:40:48.960157+05:30	SEO	Business	t	0
19923460-0f56-44c4-96db-97da58ab7729	2026-11-27 22:40:48.962913+05:30	2026-11-27 22:40:48.962913+05:30	Accounting	Business	t	0
750c4d26-64a5-4b21-96eb-e943c044da64	2026-11-27 22:40:48.963468+05:30	2026-11-27 22:40:48.963468+05:30	Sales	Business	t	0
2ad8d907-1b00-477e-8198-2f7de28c91ce	2026-11-27 22:40:48.964522+05:30	2026-11-27 22:40:48.964522+05:30	Customer Support	Business	t	0
1e2d5e81-8a89-4392-aaee-a4c1c5cdd254	2026-11-27 22:40:48.965754+05:30	2026-11-27 22:40:48.966773+05:30	Communication	Soft skill	t	0
997a0c6b-d20d-439a-a4de-935115b07bf4	2026-11-27 22:40:48.966773+05:30	2026-11-27 22:40:48.966773+05:30	Teamwork	Soft skill	t	0
0f7898e0-f204-4a3e-87db-4ac3f084ca7a	2026-11-27 22:40:48.968324+05:30	2026-11-27 22:40:48.968324+05:30	Leadership	Soft skill	t	0
62b59b6c-853d-47f9-aefe-9d8cb654448b	2026-11-27 22:40:48.972969+05:30	2026-11-27 22:40:48.972969+05:30	Problem Solving	Soft skill	t	0
215d1b37-b107-49c0-8b49-a420135102e9	2026-11-27 22:40:48.974527+05:30	2026-11-27 22:40:48.974527+05:30	Critical Thinking	Soft skill	t	0
01feefe5-c3ee-4a33-8682-4abf1af6ae89	2026-11-27 22:40:48.976078+05:30	2026-11-27 22:40:48.976078+05:30	Time Management	Soft skill	t	0
417835ef-c5d4-44c0-af9b-fff4ea8315a2	2026-11-27 22:40:48.977637+05:30	2026-11-27 22:40:48.977637+05:30	Stakeholder Management	Soft skill	t	0
3f3ee562-6c95-42d7-96d7-e379ad2a688b	2026-11-27 22:40:48.977637+05:30	2026-11-27 22:40:48.977637+05:30	Mentoring	Soft skill	t	0
9b38fbc8-dc19-4fc1-9477-766d1ffe9181	2026-11-27 22:40:48.979268+05:30	2026-11-27 22:40:48.979268+05:30	Negotiation	Soft skill	t	0
e7d9da07-7ed9-43b0-a541-c321c0043f7f	2026-11-27 22:40:48.980813+05:30	2026-11-27 22:40:48.981843+05:30	Adaptability	Soft skill	t	0
45938a61-bdf5-4044-8e9c-b5fde04909b9	2026-11-27 22:40:48.981843+05:30	2026-11-27 22:40:48.981843+05:30	Attention to Detail	Soft skill	t	0
c76c9e50-1fb7-49ae-8fbc-7f582cba5c9b	2026-11-27 22:40:48.983896+05:30	2026-11-27 22:40:48.983896+05:30	Presentation	Soft skill	t	0
\.


--
-- Data for Name: catalog_versions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."catalog_versions" ("created_at", "updated_at", "kind", "version", "synced_at") FROM stdin;
\.


--
-- Data for Name: control_outbox; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."control_outbox" ("id", "created_at", "updated_at", "event_id", "type", "payload", "sent_at", "attempts", "last_error") FROM stdin;
\.


--
-- Data for Name: django_content_type; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."django_content_type" ("id", "app_label", "model") FROM stdin;
1	tenancy	client
2	tenancy	domain
3	tenancy	internaljob
4	tenancy	supportsession
5	contenttypes	contenttype
6	sessions	session
7	candidates_global	candidate
8	candidates_global	candidateotp
9	candidates_global	candidatesession
10	candidates_global	candidateinvitationindex
11	sharing	reportshare
12	catalog	catalogplan
13	catalog	catalogsetting
14	catalog	catalogskill
15	catalog	catalogversion
16	catalog	catalogprompt
17	catalog	catalogskillalias
18	control_link	controloutbox
19	auth	permission
20	auth	group
21	accounts	user
22	accounts	passwordreset
23	accounts	userinvite
24	org	llmconfig
25	org	orgsettings
26	org	smtpconfig
27	hiring	jobdescription
28	hiring	jdskill
29	hiring	orgcandidate
30	hiring	candidateskill
31	hiring	application
32	assessments	assessment
33	assessments	question
34	assessments	assessmentproctoring
35	assessments	codingproblem
36	assessments	assessmentquestion
37	assessments	invitation
38	assessments	problemstartercode
39	assessments	problemtestcase
40	assessments	questionmcq
41	testing	attempt
42	testing	answer
43	testing	attemptquestion
44	testing	attemptsession
45	testing	codingsubmission
46	testing	consent
47	testing	proctoringevent
48	testing	result
49	testing	submissiontestresult
50	ai	aijob
51	ai	llmcall
52	audit	auditlog
53	audit	outbox
\.


--
-- Data for Name: django_migrations; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."django_migrations" ("id", "app", "name", "applied") FROM stdin;
1	accounts	0001_initial	2026-11-27 22:40:45.626613+05:30
2	ai	0001_initial	2026-11-27 22:40:45.665824+05:30
3	hiring	0001_initial	2026-11-27 22:40:45.792517+05:30
4	assessments	0001_initial	2026-11-27 22:40:46.046937+05:30
5	audit	0001_initial	2026-11-27 22:40:46.075447+05:30
6	contenttypes	0001_initial	2026-11-27 22:40:46.093043+05:30
7	contenttypes	0002_remove_content_type_name	2026-11-27 22:40:46.112697+05:30
8	auth	0001_initial	2026-11-27 22:40:46.12247+05:30
9	auth	0002_alter_permission_name_max_length	2026-11-27 22:40:46.130497+05:30
10	auth	0003_alter_user_email_max_length	2026-11-27 22:40:46.134513+05:30
11	auth	0004_alter_user_username_opts	2026-11-27 22:40:46.138857+05:30
12	auth	0005_alter_user_last_login_null	2026-11-27 22:40:46.142288+05:30
13	auth	0006_require_contenttypes_0002	2026-11-27 22:40:46.145232+05:30
14	auth	0007_alter_validators_add_error_messages	2026-11-27 22:40:46.14851+05:30
15	auth	0008_alter_user_username_max_length	2026-11-27 22:40:46.150258+05:30
16	auth	0009_alter_user_last_name_max_length	2026-11-27 22:40:46.155192+05:30
17	auth	0010_alter_group_name_max_length	2026-11-27 22:40:46.158221+05:30
18	auth	0011_update_proxy_permissions	2026-11-27 22:40:46.158221+05:30
19	auth	0012_alter_user_first_name_max_length	2026-11-27 22:40:46.16159+05:30
20	tenancy	0001_initial	2026-11-27 22:40:46.275706+05:30
21	candidates_global	0001_initial	2026-11-27 22:40:46.428957+05:30
22	catalog	0001_initial	2026-11-27 22:40:46.502176+05:30
23	control_link	0001_initial	2026-11-27 22:40:46.512932+05:30
24	org	0001_initial	2026-11-27 22:40:46.512932+05:30
25	org	0002_smtp_config	2026-11-27 22:40:46.512932+05:30
26	sessions	0001_initial	2026-11-27 22:40:46.525029+05:30
27	sharing	0001_initial	2026-11-27 22:40:46.548025+05:30
28	testing	0001_initial	2026-11-27 22:40:46.859849+05:30
29	testing	0002_proctoring_event_client_id	2026-11-27 22:40:46.904678+05:30
\.


--
-- Data for Name: django_session; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."django_session" ("session_key", "session_data", "expire_date") FROM stdin;
\.


--
-- Data for Name: internal_jobs; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."internal_jobs" ("id", "created_at", "updated_at", "job_id", "action", "slug", "status", "request", "response", "error", "finished_at") FROM stdin;
\.


--
-- Data for Name: report_shares; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."report_shares" ("id", "created_at", "updated_at", "public_id", "invitation_id", "verification_id", "snapshot", "og_image_key", "enabled", "view_count", "revoked_at", "revoked_reason", "candidate_id", "client_id") FROM stdin;
\.


--
-- Data for Name: support_sessions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."support_sessions" ("id", "created_at", "updated_at", "control_request_id", "admin_email", "reason", "token_hash", "starts_at", "ends_at", "revoked_at", "last_used_at", "client_id") FROM stdin;
\.


--
-- Data for Name: tenancy_client; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."tenancy_client" ("schema_name", "id", "control_tenant_id", "slug", "name", "status", "plan_code", "limits", "storage_bucket", "schema_version", "created_on", "activated_at", "suspended_at", "closed_at", "drop_after", "updated_at") FROM stdin;
public	7126801e-7a5e-4f77-913c-dcdeccc5ef75	\N	public	Pramanix install	active		{}			2026-11-27 22:40:50.96825+05:30	\N	\N	\N	\N	2026-11-27 22:40:50.971992+05:30
t_demo	9050f408-c228-45be-b58f-30819eeaec47	\N	demo	Demo Technologies	active		{}	pmx-demo	accounts.0001_initial;ai.0001_initial;assessments.	2026-11-27 22:40:51.024228+05:30	2026-11-27 22:40:53.194173+05:30	\N	\N	\N	2026-11-27 22:40:53.20083+05:30
\.


--
-- Data for Name: tenancy_domain; Type: TABLE DATA; Schema: public; Owner: -
--

COPY "public"."tenancy_domain" ("domain", "is_primary", "id", "created_at", "tenant_id") FROM stdin;
127.0.0.1	t	231e3e36-bf14-47f4-895c-38f8b8e3aa69	2026-11-27 22:40:51.007143+05:30	7126801e-7a5e-4f77-913c-dcdeccc5ef75
localhost	f	eeed75c9-770f-4c9c-8e97-fbd3967b8800	2026-11-27 22:40:51.017827+05:30	7126801e-7a5e-4f77-913c-dcdeccc5ef75
demo.localhost	t	4783f1f6-6932-40a3-8f04-f5adc75c1570	2026-11-27 22:40:51.025977+05:30	9050f408-c228-45be-b58f-30819eeaec47
\.


--
-- Data for Name: ai_jobs; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."ai_jobs" ("id", "created_at", "updated_at", "kind", "status", "progress", "target_type", "target_id", "params", "result", "error", "attempts", "started_at", "finished_at", "created_by_id") FROM stdin;
\.


--
-- Data for Name: answers; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."answers" ("id", "created_at", "updated_at", "selected", "is_correct", "points_awarded", "time_spent_ms", "change_count", "first_answered_at", "answered_at", "question_id", "attempt_id") FROM stdin;
\.


--
-- Data for Name: applications; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."applications" ("id", "created_at", "updated_at", "status", "match_score", "match_breakdown", "status_note", "status_changed_at", "owner_id", "jd_id", "org_candidate_id") FROM stdin;
\.


--
-- Data for Name: assessment_proctoring; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."assessment_proctoring" ("created_at", "updated_at", "assessment_id", "layer1_enabled", "max_focus_events", "block_copy_paste", "detect_second_monitor", "layer2_enabled", "snapshot_interval_sec", "face_detection", "mic_check", "layer3_enabled", "layer4_enabled", "shuffle", "per_question_timer", "no_back_navigation", "frozen_at") FROM stdin;
\.


--
-- Data for Name: assessment_questions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."assessment_questions" ("id", "created_at", "updated_at", "section", "sequence", "points", "time_limit_sec", "source", "snapshot", "validation_issues", "assessment_id", "question_id") FROM stdin;
\.


--
-- Data for Name: assessments; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."assessments" ("id", "created_at", "updated_at", "title", "purpose", "status", "language", "skills", "difficulty_profile", "difficulty_mix", "question_count", "coding_count", "duration_min", "pass_threshold", "negative_marking", "bank_mix_pct", "ai_instruction", "generation_progress", "generation_error", "approved_at", "application_id", "approved_by_id", "created_by_id", "jd_id", "org_candidate_id", "template_id") FROM stdin;
\.


--
-- Data for Name: attempt_questions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."attempt_questions" ("id", "created_at", "updated_at", "sequence", "served_at", "deadline_at", "answered_at", "marked_for_review", "locked", "assessment_question_id", "attempt_id", "question_id") FROM stdin;
\.


--
-- Data for Name: attempt_sessions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."attempt_sessions" ("id", "created_at", "updated_at", "session_key", "ip", "user_agent", "device_fingerprint", "screen_count", "started_at", "last_seen_at", "ended_at", "end_reason", "attempt_id") FROM stdin;
\.


--
-- Data for Name: attempts; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."attempts" ("id", "created_at", "updated_at", "candidate_id", "status", "started_at", "deadline_at", "submitted_at", "submit_reason", "question_order", "option_orders", "current_seq", "focus_events", "active_session_key", "reference_photo_path", "proctoring_status", "paused_reason", "start_ip", "last_ip", "proctoring", "media_deleted_at", "assessment_id", "invitation_id") FROM stdin;
\.


--
-- Data for Name: audit_log; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."audit_log" ("id", "actor_type", "actor_id", "actor_email", "action", "entity_type", "entity_id", "detail", "ip", "user_agent", "created_at") FROM stdin;
\.


--
-- Data for Name: auth_group; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."auth_group" ("id", "name") FROM stdin;
\.


--
-- Data for Name: auth_group_permissions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."auth_group_permissions" ("id", "group_id", "permission_id") FROM stdin;
\.


--
-- Data for Name: auth_permission; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."auth_permission" ("id", "name", "content_type_id", "codename") FROM stdin;
1	Can add client	1	add_client
2	Can change client	1	change_client
3	Can delete client	1	delete_client
4	Can view client	1	view_client
5	Can add domain	2	add_domain
6	Can change domain	2	change_domain
7	Can delete domain	2	delete_domain
8	Can view domain	2	view_domain
9	Can add internal job	3	add_internaljob
10	Can change internal job	3	change_internaljob
11	Can delete internal job	3	delete_internaljob
12	Can view internal job	3	view_internaljob
13	Can add support session	4	add_supportsession
14	Can change support session	4	change_supportsession
15	Can delete support session	4	delete_supportsession
16	Can view support session	4	view_supportsession
17	Can add content type	5	add_contenttype
18	Can change content type	5	change_contenttype
19	Can delete content type	5	delete_contenttype
20	Can view content type	5	view_contenttype
21	Can add session	6	add_session
22	Can change session	6	change_session
23	Can delete session	6	delete_session
24	Can view session	6	view_session
25	Can add candidate	7	add_candidate
26	Can change candidate	7	change_candidate
27	Can delete candidate	7	delete_candidate
28	Can view candidate	7	view_candidate
29	Can add candidate otp	8	add_candidateotp
30	Can change candidate otp	8	change_candidateotp
31	Can delete candidate otp	8	delete_candidateotp
32	Can view candidate otp	8	view_candidateotp
33	Can add candidate session	9	add_candidatesession
34	Can change candidate session	9	change_candidatesession
35	Can delete candidate session	9	delete_candidatesession
36	Can view candidate session	9	view_candidatesession
37	Can add candidate invitation index	10	add_candidateinvitationindex
38	Can change candidate invitation index	10	change_candidateinvitationindex
39	Can delete candidate invitation index	10	delete_candidateinvitationindex
40	Can view candidate invitation index	10	view_candidateinvitationindex
41	Can add report share	11	add_reportshare
42	Can change report share	11	change_reportshare
43	Can delete report share	11	delete_reportshare
44	Can view report share	11	view_reportshare
45	Can add catalog plan	12	add_catalogplan
46	Can change catalog plan	12	change_catalogplan
47	Can delete catalog plan	12	delete_catalogplan
48	Can view catalog plan	12	view_catalogplan
49	Can add catalog setting	13	add_catalogsetting
50	Can change catalog setting	13	change_catalogsetting
51	Can delete catalog setting	13	delete_catalogsetting
52	Can view catalog setting	13	view_catalogsetting
53	Can add catalog skill	14	add_catalogskill
54	Can change catalog skill	14	change_catalogskill
55	Can delete catalog skill	14	delete_catalogskill
56	Can view catalog skill	14	view_catalogskill
57	Can add catalog version	15	add_catalogversion
58	Can change catalog version	15	change_catalogversion
59	Can delete catalog version	15	delete_catalogversion
60	Can view catalog version	15	view_catalogversion
61	Can add catalog prompt	16	add_catalogprompt
62	Can change catalog prompt	16	change_catalogprompt
63	Can delete catalog prompt	16	delete_catalogprompt
64	Can view catalog prompt	16	view_catalogprompt
65	Can add catalog skill alias	17	add_catalogskillalias
66	Can change catalog skill alias	17	change_catalogskillalias
67	Can delete catalog skill alias	17	delete_catalogskillalias
68	Can view catalog skill alias	17	view_catalogskillalias
69	Can add control outbox	18	add_controloutbox
70	Can change control outbox	18	change_controloutbox
71	Can delete control outbox	18	delete_controloutbox
72	Can view control outbox	18	view_controloutbox
73	Can add permission	19	add_permission
74	Can change permission	19	change_permission
75	Can delete permission	19	delete_permission
76	Can view permission	19	view_permission
77	Can add group	20	add_group
78	Can change group	20	change_group
79	Can delete group	20	delete_group
80	Can view group	20	view_group
81	Can add user	21	add_user
82	Can change user	21	change_user
83	Can delete user	21	delete_user
84	Can view user	21	view_user
85	Can add password reset	22	add_passwordreset
86	Can change password reset	22	change_passwordreset
87	Can delete password reset	22	delete_passwordreset
88	Can view password reset	22	view_passwordreset
89	Can add user invite	23	add_userinvite
90	Can change user invite	23	change_userinvite
91	Can delete user invite	23	delete_userinvite
92	Can view user invite	23	view_userinvite
93	Can add llm config	24	add_llmconfig
94	Can change llm config	24	change_llmconfig
95	Can delete llm config	24	delete_llmconfig
96	Can view llm config	24	view_llmconfig
97	Can add org settings	25	add_orgsettings
98	Can change org settings	25	change_orgsettings
99	Can delete org settings	25	delete_orgsettings
100	Can view org settings	25	view_orgsettings
101	Can add smtp config	26	add_smtpconfig
102	Can change smtp config	26	change_smtpconfig
103	Can delete smtp config	26	delete_smtpconfig
104	Can view smtp config	26	view_smtpconfig
105	Can add job description	27	add_jobdescription
106	Can change job description	27	change_jobdescription
107	Can delete job description	27	delete_jobdescription
108	Can view job description	27	view_jobdescription
109	Can add jd skill	28	add_jdskill
110	Can change jd skill	28	change_jdskill
111	Can delete jd skill	28	delete_jdskill
112	Can view jd skill	28	view_jdskill
113	Can add org candidate	29	add_orgcandidate
114	Can change org candidate	29	change_orgcandidate
115	Can delete org candidate	29	delete_orgcandidate
116	Can view org candidate	29	view_orgcandidate
117	Can add candidate skill	30	add_candidateskill
118	Can change candidate skill	30	change_candidateskill
119	Can delete candidate skill	30	delete_candidateskill
120	Can view candidate skill	30	view_candidateskill
121	Can add application	31	add_application
122	Can change application	31	change_application
123	Can delete application	31	delete_application
124	Can view application	31	view_application
125	Can add assessment	32	add_assessment
126	Can change assessment	32	change_assessment
127	Can delete assessment	32	delete_assessment
128	Can view assessment	32	view_assessment
129	Can add question	33	add_question
130	Can change question	33	change_question
131	Can delete question	33	delete_question
132	Can view question	33	view_question
133	Can add assessment proctoring	34	add_assessmentproctoring
134	Can change assessment proctoring	34	change_assessmentproctoring
135	Can delete assessment proctoring	34	delete_assessmentproctoring
136	Can view assessment proctoring	34	view_assessmentproctoring
137	Can add coding problem	35	add_codingproblem
138	Can change coding problem	35	change_codingproblem
139	Can delete coding problem	35	delete_codingproblem
140	Can view coding problem	35	view_codingproblem
141	Can add assessment question	36	add_assessmentquestion
142	Can change assessment question	36	change_assessmentquestion
143	Can delete assessment question	36	delete_assessmentquestion
144	Can view assessment question	36	view_assessmentquestion
145	Can add invitation	37	add_invitation
146	Can change invitation	37	change_invitation
147	Can delete invitation	37	delete_invitation
148	Can view invitation	37	view_invitation
149	Can add problem starter code	38	add_problemstartercode
150	Can change problem starter code	38	change_problemstartercode
151	Can delete problem starter code	38	delete_problemstartercode
152	Can view problem starter code	38	view_problemstartercode
153	Can add problem test case	39	add_problemtestcase
154	Can change problem test case	39	change_problemtestcase
155	Can delete problem test case	39	delete_problemtestcase
156	Can view problem test case	39	view_problemtestcase
157	Can add question mcq	40	add_questionmcq
158	Can change question mcq	40	change_questionmcq
159	Can delete question mcq	40	delete_questionmcq
160	Can view question mcq	40	view_questionmcq
161	Can add attempt	41	add_attempt
162	Can change attempt	41	change_attempt
163	Can delete attempt	41	delete_attempt
164	Can view attempt	41	view_attempt
165	Can add answer	42	add_answer
166	Can change answer	42	change_answer
167	Can delete answer	42	delete_answer
168	Can view answer	42	view_answer
169	Can add attempt question	43	add_attemptquestion
170	Can change attempt question	43	change_attemptquestion
171	Can delete attempt question	43	delete_attemptquestion
172	Can view attempt question	43	view_attemptquestion
173	Can add attempt session	44	add_attemptsession
174	Can change attempt session	44	change_attemptsession
175	Can delete attempt session	44	delete_attemptsession
176	Can view attempt session	44	view_attemptsession
177	Can add coding submission	45	add_codingsubmission
178	Can change coding submission	45	change_codingsubmission
179	Can delete coding submission	45	delete_codingsubmission
180	Can view coding submission	45	view_codingsubmission
181	Can add consent	46	add_consent
182	Can change consent	46	change_consent
183	Can delete consent	46	delete_consent
184	Can view consent	46	view_consent
185	Can add proctoring event	47	add_proctoringevent
186	Can change proctoring event	47	change_proctoringevent
187	Can delete proctoring event	47	delete_proctoringevent
188	Can view proctoring event	47	view_proctoringevent
189	Can add result	48	add_result
190	Can change result	48	change_result
191	Can delete result	48	delete_result
192	Can view result	48	view_result
193	Can add submission test result	49	add_submissiontestresult
194	Can change submission test result	49	change_submissiontestresult
195	Can delete submission test result	49	delete_submissiontestresult
196	Can view submission test result	49	view_submissiontestresult
197	Can add ai job	50	add_aijob
198	Can change ai job	50	change_aijob
199	Can delete ai job	50	delete_aijob
200	Can view ai job	50	view_aijob
201	Can add llm call	51	add_llmcall
202	Can change llm call	51	change_llmcall
203	Can delete llm call	51	delete_llmcall
204	Can view llm call	51	view_llmcall
205	Can add audit log	52	add_auditlog
206	Can change audit log	52	change_auditlog
207	Can delete audit log	52	delete_auditlog
208	Can view audit log	52	view_auditlog
209	Can add outbox	53	add_outbox
210	Can change outbox	53	change_outbox
211	Can delete outbox	53	delete_outbox
212	Can view outbox	53	view_outbox
\.


--
-- Data for Name: candidate_skills; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."candidate_skills" ("id", "created_at", "updated_at", "skill_name", "catalog_skill_id", "years", "source", "org_candidate_id") FROM stdin;
\.


--
-- Data for Name: coding_problems; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."coding_problems" ("created_at", "updated_at", "question_id", "input_format", "output_format", "constraints", "examples", "time_limit_ms", "memory_mb", "allowed_languages", "reference_language", "reference_solution_enc", "verification_status", "verification_attempts", "verified_at", "verification_detail") FROM stdin;
\.


--
-- Data for Name: coding_submissions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."coding_submissions" ("id", "created_at", "updated_at", "language", "source_code", "status", "submit_count", "passed_weight", "total_weight", "passed_cases", "total_cases", "points_earned", "compile_output", "judge0_batch_id", "auto_submitted", "grade_attempts", "submitted_at", "graded_at", "attempt_id", "question_id") FROM stdin;
\.


--
-- Data for Name: consents; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."consents" ("id", "created_at", "updated_at", "candidate_id", "scopes", "text_version", "language", "retention_days_shown", "accepted_at", "declined_at", "ip", "user_agent", "attempt_id", "invitation_id") FROM stdin;
\.


--
-- Data for Name: django_content_type; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."django_content_type" ("id", "app_label", "model") FROM stdin;
1	tenancy	client
2	tenancy	domain
3	tenancy	internaljob
4	tenancy	supportsession
5	contenttypes	contenttype
6	sessions	session
7	candidates_global	candidate
8	candidates_global	candidateotp
9	candidates_global	candidatesession
10	candidates_global	candidateinvitationindex
11	sharing	reportshare
12	catalog	catalogplan
13	catalog	catalogsetting
14	catalog	catalogskill
15	catalog	catalogversion
16	catalog	catalogprompt
17	catalog	catalogskillalias
18	control_link	controloutbox
19	auth	permission
20	auth	group
21	accounts	user
22	accounts	passwordreset
23	accounts	userinvite
24	org	llmconfig
25	org	orgsettings
26	org	smtpconfig
27	hiring	jobdescription
28	hiring	jdskill
29	hiring	orgcandidate
30	hiring	candidateskill
31	hiring	application
32	assessments	assessment
33	assessments	question
34	assessments	assessmentproctoring
35	assessments	codingproblem
36	assessments	assessmentquestion
37	assessments	invitation
38	assessments	problemstartercode
39	assessments	problemtestcase
40	assessments	questionmcq
41	testing	attempt
42	testing	answer
43	testing	attemptquestion
44	testing	attemptsession
45	testing	codingsubmission
46	testing	consent
47	testing	proctoringevent
48	testing	result
49	testing	submissiontestresult
50	ai	aijob
51	ai	llmcall
52	audit	auditlog
53	audit	outbox
\.


--
-- Data for Name: django_migrations; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."django_migrations" ("id", "app", "name", "applied") FROM stdin;
1	accounts	0001_initial	2026-11-27 22:40:51.17045+05:30
2	ai	0001_initial	2026-11-27 22:40:51.200251+05:30
3	hiring	0001_initial	2026-11-27 22:40:51.468143+05:30
4	assessments	0001_initial	2026-11-27 22:40:51.884141+05:30
5	audit	0001_initial	2026-11-27 22:40:51.902085+05:30
6	contenttypes	0001_initial	2026-11-27 22:40:51.909802+05:30
7	contenttypes	0002_remove_content_type_name	2026-11-27 22:40:51.925857+05:30
8	auth	0001_initial	2026-11-27 22:40:51.967555+05:30
9	auth	0002_alter_permission_name_max_length	2026-11-27 22:40:51.973527+05:30
10	auth	0003_alter_user_email_max_length	2026-11-27 22:40:51.976893+05:30
11	auth	0004_alter_user_username_opts	2026-11-27 22:40:51.98192+05:30
12	auth	0005_alter_user_last_login_null	2026-11-27 22:40:51.985392+05:30
13	auth	0006_require_contenttypes_0002	2026-11-27 22:40:51.985392+05:30
14	auth	0007_alter_validators_add_error_messages	2026-11-27 22:40:51.99117+05:30
15	auth	0008_alter_user_username_max_length	2026-11-27 22:40:51.993084+05:30
16	auth	0009_alter_user_last_name_max_length	2026-11-27 22:40:51.995899+05:30
17	auth	0010_alter_group_name_max_length	2026-11-27 22:40:51.999425+05:30
18	auth	0011_update_proxy_permissions	2026-11-27 22:40:52.089086+05:30
19	auth	0012_alter_user_first_name_max_length	2026-11-27 22:40:52.128085+05:30
20	tenancy	0001_initial	2026-11-27 22:40:52.143673+05:30
21	candidates_global	0001_initial	2026-11-27 22:40:52.152454+05:30
22	catalog	0001_initial	2026-11-27 22:40:52.160161+05:30
23	control_link	0001_initial	2026-11-27 22:40:52.160161+05:30
24	org	0001_initial	2026-11-27 22:40:52.175573+05:30
25	org	0002_smtp_config	2026-11-27 22:40:52.186265+05:30
26	sessions	0001_initial	2026-11-27 22:40:52.19551+05:30
27	sharing	0001_initial	2026-11-27 22:40:52.197414+05:30
28	testing	0001_initial	2026-11-27 22:40:52.689699+05:30
29	testing	0002_proctoring_event_client_id	2026-11-27 22:40:52.824861+05:30
\.


--
-- Data for Name: django_session; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."django_session" ("session_key", "session_data", "expire_date") FROM stdin;
\.


--
-- Data for Name: invitations; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."invitations" ("id", "created_at", "updated_at", "candidate_id", "token_hash", "token_enc", "status", "expires_at", "message", "sent_at", "email_sent", "reminder_sent_at", "reissue_reason", "consent_declined_at", "application_id", "assessment_id", "org_candidate_id", "reissue_of_id", "sent_by_id", "superseded_by_id") FROM stdin;
\.


--
-- Data for Name: jd_skills; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."jd_skills" ("id", "created_at", "updated_at", "skill_name", "catalog_skill_id", "importance", "weight", "expected_years", "jd_id") FROM stdin;
\.


--
-- Data for Name: job_descriptions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."job_descriptions" ("id", "created_at", "updated_at", "title", "department", "location", "employment_type", "experience_min", "experience_max", "description_text", "source_file_path", "seniority", "status", "extraction_status", "embedding", "opened_at", "closed_at", "owner_id") FROM stdin;
\.


--
-- Data for Name: llm_calls; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."llm_calls" ("id", "created_at", "updated_at", "feature", "provider", "model", "via_fallback", "tokens_in", "tokens_out", "latency_ms", "outcome", "error", "related_type", "related_id", "created_by_id") FROM stdin;
\.


--
-- Data for Name: llm_config; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."llm_config" ("created_at", "updated_at", "id", "mode", "provider", "base_url", "api_version", "api_key_enc", "model_small", "model_large", "model_embedding", "fallback_to_platform", "last_tested_at", "last_test_ok", "last_test_message") FROM stdin;
2026-11-27 22:40:53.174894+05:30	2026-11-27 22:40:53.174894+05:30	1	platform								t	\N	\N	
\.


--
-- Data for Name: org_candidates; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."org_candidates" ("id", "created_at", "updated_at", "candidate_id", "email", "name", "phone", "location", "current_title", "total_experience_years", "resume_path", "resume_filename", "resume_text", "resume_sha256", "parsed", "parse_status", "parse_error", "embedding", "notes", "anonymised_at", "owner_id") FROM stdin;
\.


--
-- Data for Name: org_settings; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."org_settings" ("created_at", "updated_at", "id", "display_name", "logo_path", "brand_color", "report_footer", "hr_contact_email", "default_language", "enabled_languages", "timezone", "default_duration_min", "default_pass_threshold", "bank_mix_pct", "negative_marking", "default_link_validity_hours", "max_focus_events", "integrity_weights", "proctoring_defaults", "proctoring_retention_days", "hr_sees_all_candidates", "report_mode", "retention_days") FROM stdin;
2026-11-27 22:40:53.128477+05:30	2026-11-27 22:40:53.156099+05:30	1	Demo Technologies		#5B5BF6			en	["en"]	Asia/Kolkata	30	60	50	f	72	3	{"no_face": 10, "snapshot": 0, "ip_change": 15, "tab_switch": 8, "fast_answer": 5, "right_click": 3, "window_blur": 8, "copy_attempt": 3, "large_insert": 5, "looking_away": 5, "paste_attempt": 3, "camera_stopped": 15, "multiple_faces": 20, "second_monitor": 15, "voice_detected": 5, "fullscreen_exit": 8, "session_replaced": 25, "shortcut_blocked": 3, "screen_share_stopped": 15}	{"shuffle": true, "mic_check": false, "face_detection": true, "layer1_enabled": true, "layer2_enabled": false, "layer3_enabled": false, "layer4_enabled": true, "block_copy_paste": true, "max_focus_events": 3, "no_back_navigation": false, "per_question_timer": false, "detect_second_monitor": true, "snapshot_interval_sec": 45}	30	t	band	180
\.


--
-- Data for Name: outbox; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."outbox" ("id", "created_at", "updated_at", "event_type", "payload", "processed_at", "attempts", "last_error") FROM stdin;
\.


--
-- Data for Name: password_resets; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."password_resets" ("id", "created_at", "updated_at", "token_hash", "expires_at", "used_at", "requested_ip", "user_id") FROM stdin;
\.


--
-- Data for Name: problem_starter_codes; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."problem_starter_codes" ("id", "created_at", "updated_at", "language", "code", "question_id") FROM stdin;
\.


--
-- Data for Name: problem_test_cases; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."problem_test_cases" ("id", "created_at", "updated_at", "visibility", "input", "expected_output", "weight", "sequence", "explanation", "question_id") FROM stdin;
\.


--
-- Data for Name: proctoring_events; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."proctoring_events" ("id", "layer", "type", "severity", "question_seq", "detail", "snapshot_path", "client_ts", "server_ts", "counted", "weight_applied", "attempt_id", "client_event_id") FROM stdin;
\.


--
-- Data for Name: question_mcq; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."question_mcq" ("id", "created_at", "updated_at", "position", "text", "is_correct", "question_id") FROM stdin;
\.


--
-- Data for Name: questions; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."questions" ("id", "created_at", "updated_at", "type", "title", "text", "skill_name", "catalog_skill_id", "difficulty", "explanation", "default_points", "source", "status", "language", "content_hash", "embedding", "times_served", "times_correct", "approved_at", "retired_at", "created_by_id", "origin_question_id") FROM stdin;
\.


--
-- Data for Name: results; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."results" ("id", "created_at", "updated_at", "total_points", "earned_points", "percentage", "band", "passed", "section_scores", "skill_scores", "answered_count", "correct_count", "time_used_sec", "integrity_score", "integrity_label", "integrity_flags", "coding_pending", "verification_id", "recommendation", "recommended_at", "pdf_path", "pdf_generated_at", "similarity_flags", "computed_at", "attempt_id", "recommended_by_id") FROM stdin;
\.


--
-- Data for Name: smtp_config; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."smtp_config" ("created_at", "updated_at", "id", "mode", "host", "port", "security", "username", "password_enc", "from_email", "from_name", "reply_to", "fallback_to_platform", "last_tested_at", "last_test_ok", "last_test_message") FROM stdin;
\.


--
-- Data for Name: submission_test_results; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."submission_test_results" ("id", "created_at", "updated_at", "passed", "status", "time_ms", "memory_kb", "stdout", "submission_id", "test_case_id") FROM stdin;
\.


--
-- Data for Name: user_invites; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."user_invites" ("id", "created_at", "updated_at", "email", "name", "role", "token_hash", "expires_at", "accepted_at", "revoked_at", "invited_by_id") FROM stdin;
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: t_demo; Owner: -
--

COPY "t_demo"."users" ("id", "created_at", "updated_at", "email", "name", "role", "status", "password_hash", "last_login_at", "failed_logins", "locked_until", "must_change_password", "temp_password_expires_at", "password_changed_at", "auth_version", "preferred_language", "title", "totp_secret_enc", "totp_enabled", "invited_at", "deactivated_at", "created_by_id") FROM stdin;
fdbfc6bc-d7ec-4922-976d-541e5d2cb0c1	2026-11-27 22:40:53.207458+05:30	2026-11-27 22:40:53.284212+05:30	admin@demo.test	Asha Admin	org_admin	active	argon2$argon2id$v=19$m=102400,t=2,p=8$ZkhGSUhrWEVvOFk4ZEFlZjhUOTNXQg$r8Do7WixpezUuAraWJ8rtiDLWVeHGBAK45J9CDVeuB4	\N	0	\N	f	\N	2026-11-27 22:40:53.284212+05:30	2				f	\N	\N	\N
fd47447b-5c55-4b62-9f6b-b5c2d24158c7	2026-11-27 22:40:53.30981+05:30	2026-11-27 22:40:53.382166+05:30	hr@demo.test	Ravi Recruiter	hr	active	argon2$argon2id$v=19$m=102400,t=2,p=8$QjNseUlIOGU4TkwxSEYybE50MmxudA$WpsSJv1csDhcpW6l7ufqkfgSMAQAoV8P7TjLLZn/qmQ	\N	0	\N	f	\N	2026-11-27 22:40:53.382166+05:30	2				f	\N	\N	\N
\.


--
-- Name: django_content_type_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('"public"."django_content_type_id_seq"', 53, true);


--
-- Name: django_migrations_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('"public"."django_migrations_id_seq"', 29, true);


--
-- Name: audit_log_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."audit_log_id_seq"', 1, false);


--
-- Name: auth_group_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."auth_group_id_seq"', 1, false);


--
-- Name: auth_group_permissions_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."auth_group_permissions_id_seq"', 1, false);


--
-- Name: auth_permission_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."auth_permission_id_seq"', 212, true);


--
-- Name: django_content_type_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."django_content_type_id_seq"', 53, true);


--
-- Name: django_migrations_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."django_migrations_id_seq"', 29, true);


--
-- Name: proctoring_events_id_seq; Type: SEQUENCE SET; Schema: t_demo; Owner: -
--

SELECT pg_catalog.setval('"t_demo"."proctoring_events_id_seq"', 1, false);


--
-- Name: candidate_invitation_index candidate_invitation_index_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_invitation_index"
    ADD CONSTRAINT "candidate_invitation_index_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_otps candidate_otps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_otps"
    ADD CONSTRAINT "candidate_otps_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_sessions candidate_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_sessions"
    ADD CONSTRAINT "candidate_sessions_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_sessions candidate_sessions_refresh_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_sessions"
    ADD CONSTRAINT "candidate_sessions_refresh_token_hash_key" UNIQUE ("refresh_token_hash");


--
-- Name: candidates candidates_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidates"
    ADD CONSTRAINT "candidates_email_key" UNIQUE ("email");


--
-- Name: candidates candidates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidates"
    ADD CONSTRAINT "candidates_pkey" PRIMARY KEY ("id");


--
-- Name: catalog_plans catalog_plans_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_plans"
    ADD CONSTRAINT "catalog_plans_code_key" UNIQUE ("code");


--
-- Name: catalog_plans catalog_plans_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_plans"
    ADD CONSTRAINT "catalog_plans_pkey" PRIMARY KEY ("id");


--
-- Name: catalog_prompts catalog_prompts_feature_version_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_prompts"
    ADD CONSTRAINT "catalog_prompts_feature_version_uniq" UNIQUE ("feature", "version");


--
-- Name: catalog_prompts catalog_prompts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_prompts"
    ADD CONSTRAINT "catalog_prompts_pkey" PRIMARY KEY ("id");


--
-- Name: catalog_settings catalog_settings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_settings"
    ADD CONSTRAINT "catalog_settings_pkey" PRIMARY KEY ("key");


--
-- Name: catalog_skill_aliases catalog_skill_aliases_alias_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_skill_aliases"
    ADD CONSTRAINT "catalog_skill_aliases_alias_key" UNIQUE ("alias");


--
-- Name: catalog_skill_aliases catalog_skill_aliases_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_skill_aliases"
    ADD CONSTRAINT "catalog_skill_aliases_pkey" PRIMARY KEY ("id");


--
-- Name: catalog_skills catalog_skills_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_skills"
    ADD CONSTRAINT "catalog_skills_name_key" UNIQUE ("name");


--
-- Name: catalog_skills catalog_skills_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_skills"
    ADD CONSTRAINT "catalog_skills_pkey" PRIMARY KEY ("id");


--
-- Name: catalog_versions catalog_versions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_versions"
    ADD CONSTRAINT "catalog_versions_pkey" PRIMARY KEY ("kind");


--
-- Name: candidate_invitation_index cii_client_invitation_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_invitation_index"
    ADD CONSTRAINT "cii_client_invitation_uniq" UNIQUE ("client_id", "invitation_id");


--
-- Name: control_outbox control_outbox_event_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."control_outbox"
    ADD CONSTRAINT "control_outbox_event_id_key" UNIQUE ("event_id");


--
-- Name: control_outbox control_outbox_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."control_outbox"
    ADD CONSTRAINT "control_outbox_pkey" PRIMARY KEY ("id");


--
-- Name: django_content_type django_content_type_app_label_model_76bd3d3b_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."django_content_type"
    ADD CONSTRAINT "django_content_type_app_label_model_76bd3d3b_uniq" UNIQUE ("app_label", "model");


--
-- Name: django_content_type django_content_type_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."django_content_type"
    ADD CONSTRAINT "django_content_type_pkey" PRIMARY KEY ("id");


--
-- Name: django_migrations django_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."django_migrations"
    ADD CONSTRAINT "django_migrations_pkey" PRIMARY KEY ("id");


--
-- Name: django_session django_session_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."django_session"
    ADD CONSTRAINT "django_session_pkey" PRIMARY KEY ("session_key");


--
-- Name: internal_jobs internal_jobs_job_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."internal_jobs"
    ADD CONSTRAINT "internal_jobs_job_id_key" UNIQUE ("job_id");


--
-- Name: internal_jobs internal_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."internal_jobs"
    ADD CONSTRAINT "internal_jobs_pkey" PRIMARY KEY ("id");


--
-- Name: report_shares report_shares_client_inv_uniq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."report_shares"
    ADD CONSTRAINT "report_shares_client_inv_uniq" UNIQUE ("client_id", "invitation_id");


--
-- Name: report_shares report_shares_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."report_shares"
    ADD CONSTRAINT "report_shares_pkey" PRIMARY KEY ("id");


--
-- Name: report_shares report_shares_public_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."report_shares"
    ADD CONSTRAINT "report_shares_public_id_key" UNIQUE ("public_id");


--
-- Name: support_sessions support_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."support_sessions"
    ADD CONSTRAINT "support_sessions_pkey" PRIMARY KEY ("id");


--
-- Name: support_sessions support_sessions_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."support_sessions"
    ADD CONSTRAINT "support_sessions_token_hash_key" UNIQUE ("token_hash");


--
-- Name: tenancy_client tenancy_client_control_tenant_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_client"
    ADD CONSTRAINT "tenancy_client_control_tenant_id_key" UNIQUE ("control_tenant_id");


--
-- Name: tenancy_client tenancy_client_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_client"
    ADD CONSTRAINT "tenancy_client_pkey" PRIMARY KEY ("id");


--
-- Name: tenancy_client tenancy_client_schema_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_client"
    ADD CONSTRAINT "tenancy_client_schema_name_key" UNIQUE ("schema_name");


--
-- Name: tenancy_client tenancy_client_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_client"
    ADD CONSTRAINT "tenancy_client_slug_key" UNIQUE ("slug");


--
-- Name: tenancy_domain tenancy_domain_domain_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_domain"
    ADD CONSTRAINT "tenancy_domain_domain_key" UNIQUE ("domain");


--
-- Name: tenancy_domain tenancy_domain_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_domain"
    ADD CONSTRAINT "tenancy_domain_pkey" PRIMARY KEY ("id");


--
-- Name: ai_jobs ai_jobs_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."ai_jobs"
    ADD CONSTRAINT "ai_jobs_pkey" PRIMARY KEY ("id");


--
-- Name: answers answers_attempt_question_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."answers"
    ADD CONSTRAINT "answers_attempt_question_uniq" UNIQUE ("attempt_id", "question_id");


--
-- Name: answers answers_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."answers"
    ADD CONSTRAINT "answers_pkey" PRIMARY KEY ("id");


--
-- Name: applications applications_jd_candidate_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."applications"
    ADD CONSTRAINT "applications_jd_candidate_uniq" UNIQUE ("jd_id", "org_candidate_id");


--
-- Name: applications applications_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."applications"
    ADD CONSTRAINT "applications_pkey" PRIMARY KEY ("id");


--
-- Name: assessment_proctoring assessment_proctoring_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_proctoring"
    ADD CONSTRAINT "assessment_proctoring_pkey" PRIMARY KEY ("assessment_id");


--
-- Name: assessment_questions assessment_questions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_questions"
    ADD CONSTRAINT "assessment_questions_pkey" PRIMARY KEY ("id");


--
-- Name: assessment_questions assessment_questions_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_questions"
    ADD CONSTRAINT "assessment_questions_uniq" UNIQUE ("assessment_id", "question_id");


--
-- Name: assessments assessments_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_pkey" PRIMARY KEY ("id");


--
-- Name: attempt_questions attempt_questions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_pkey" PRIMARY KEY ("id");


--
-- Name: attempt_questions attempt_questions_seq_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_seq_uniq" UNIQUE ("attempt_id", "sequence");


--
-- Name: attempt_questions attempt_questions_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_uniq" UNIQUE ("attempt_id", "question_id");


--
-- Name: attempt_sessions attempt_sessions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_sessions"
    ADD CONSTRAINT "attempt_sessions_pkey" PRIMARY KEY ("id");


--
-- Name: attempts attempts_invitation_id_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempts"
    ADD CONSTRAINT "attempts_invitation_id_key" UNIQUE ("invitation_id");


--
-- Name: attempts attempts_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempts"
    ADD CONSTRAINT "attempts_pkey" PRIMARY KEY ("id");


--
-- Name: audit_log audit_log_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."audit_log"
    ADD CONSTRAINT "audit_log_pkey" PRIMARY KEY ("id");


--
-- Name: auth_group auth_group_name_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group"
    ADD CONSTRAINT "auth_group_name_key" UNIQUE ("name");


--
-- Name: auth_group_permissions auth_group_permissions_group_id_permission_id_0cd325b0_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group_permissions"
    ADD CONSTRAINT "auth_group_permissions_group_id_permission_id_0cd325b0_uniq" UNIQUE ("group_id", "permission_id");


--
-- Name: auth_group_permissions auth_group_permissions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group_permissions"
    ADD CONSTRAINT "auth_group_permissions_pkey" PRIMARY KEY ("id");


--
-- Name: auth_group auth_group_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group"
    ADD CONSTRAINT "auth_group_pkey" PRIMARY KEY ("id");


--
-- Name: auth_permission auth_permission_content_type_id_codename_01ab375a_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_permission"
    ADD CONSTRAINT "auth_permission_content_type_id_codename_01ab375a_uniq" UNIQUE ("content_type_id", "codename");


--
-- Name: auth_permission auth_permission_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_permission"
    ADD CONSTRAINT "auth_permission_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_skills candidate_skills_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."candidate_skills"
    ADD CONSTRAINT "candidate_skills_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_skills candidate_skills_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."candidate_skills"
    ADD CONSTRAINT "candidate_skills_uniq" UNIQUE ("org_candidate_id", "skill_name");


--
-- Name: coding_problems coding_problems_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_problems"
    ADD CONSTRAINT "coding_problems_pkey" PRIMARY KEY ("question_id");


--
-- Name: coding_submissions coding_submissions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_submissions"
    ADD CONSTRAINT "coding_submissions_pkey" PRIMARY KEY ("id");


--
-- Name: coding_submissions coding_submissions_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_submissions"
    ADD CONSTRAINT "coding_submissions_uniq" UNIQUE ("attempt_id", "question_id");


--
-- Name: consents consents_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."consents"
    ADD CONSTRAINT "consents_pkey" PRIMARY KEY ("id");


--
-- Name: django_content_type django_content_type_app_label_model_76bd3d3b_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."django_content_type"
    ADD CONSTRAINT "django_content_type_app_label_model_76bd3d3b_uniq" UNIQUE ("app_label", "model");


--
-- Name: django_content_type django_content_type_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."django_content_type"
    ADD CONSTRAINT "django_content_type_pkey" PRIMARY KEY ("id");


--
-- Name: django_migrations django_migrations_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."django_migrations"
    ADD CONSTRAINT "django_migrations_pkey" PRIMARY KEY ("id");


--
-- Name: django_session django_session_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."django_session"
    ADD CONSTRAINT "django_session_pkey" PRIMARY KEY ("session_key");


--
-- Name: invitations invitations_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_pkey" PRIMARY KEY ("id");


--
-- Name: invitations invitations_token_hash_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_token_hash_key" UNIQUE ("token_hash");


--
-- Name: jd_skills jd_skills_jd_skill_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."jd_skills"
    ADD CONSTRAINT "jd_skills_jd_skill_uniq" UNIQUE ("jd_id", "skill_name");


--
-- Name: jd_skills jd_skills_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."jd_skills"
    ADD CONSTRAINT "jd_skills_pkey" PRIMARY KEY ("id");


--
-- Name: job_descriptions job_descriptions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."job_descriptions"
    ADD CONSTRAINT "job_descriptions_pkey" PRIMARY KEY ("id");


--
-- Name: llm_calls llm_calls_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."llm_calls"
    ADD CONSTRAINT "llm_calls_pkey" PRIMARY KEY ("id");


--
-- Name: llm_config llm_config_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."llm_config"
    ADD CONSTRAINT "llm_config_pkey" PRIMARY KEY ("id");


--
-- Name: org_candidates org_candidates_email_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."org_candidates"
    ADD CONSTRAINT "org_candidates_email_key" UNIQUE ("email");


--
-- Name: org_candidates org_candidates_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."org_candidates"
    ADD CONSTRAINT "org_candidates_pkey" PRIMARY KEY ("id");


--
-- Name: org_settings org_settings_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."org_settings"
    ADD CONSTRAINT "org_settings_pkey" PRIMARY KEY ("id");


--
-- Name: outbox outbox_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."outbox"
    ADD CONSTRAINT "outbox_pkey" PRIMARY KEY ("id");


--
-- Name: password_resets password_resets_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."password_resets"
    ADD CONSTRAINT "password_resets_pkey" PRIMARY KEY ("id");


--
-- Name: password_resets password_resets_token_hash_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."password_resets"
    ADD CONSTRAINT "password_resets_token_hash_key" UNIQUE ("token_hash");


--
-- Name: problem_starter_codes problem_starter_codes_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."problem_starter_codes"
    ADD CONSTRAINT "problem_starter_codes_pkey" PRIMARY KEY ("id");


--
-- Name: problem_starter_codes problem_starter_codes_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."problem_starter_codes"
    ADD CONSTRAINT "problem_starter_codes_uniq" UNIQUE ("question_id", "language");


--
-- Name: problem_test_cases problem_test_cases_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."problem_test_cases"
    ADD CONSTRAINT "problem_test_cases_pkey" PRIMARY KEY ("id");


--
-- Name: proctoring_events proctoring_events_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."proctoring_events"
    ADD CONSTRAINT "proctoring_events_pkey" PRIMARY KEY ("id");


--
-- Name: question_mcq question_mcq_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."question_mcq"
    ADD CONSTRAINT "question_mcq_pkey" PRIMARY KEY ("id");


--
-- Name: question_mcq question_mcq_pos_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."question_mcq"
    ADD CONSTRAINT "question_mcq_pos_uniq" UNIQUE ("question_id", "position");


--
-- Name: questions questions_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."questions"
    ADD CONSTRAINT "questions_pkey" PRIMARY KEY ("id");


--
-- Name: results results_attempt_id_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."results"
    ADD CONSTRAINT "results_attempt_id_key" UNIQUE ("attempt_id");


--
-- Name: results results_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."results"
    ADD CONSTRAINT "results_pkey" PRIMARY KEY ("id");


--
-- Name: results results_verification_id_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."results"
    ADD CONSTRAINT "results_verification_id_key" UNIQUE ("verification_id");


--
-- Name: smtp_config smtp_config_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."smtp_config"
    ADD CONSTRAINT "smtp_config_pkey" PRIMARY KEY ("id");


--
-- Name: submission_test_results submission_test_results_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."submission_test_results"
    ADD CONSTRAINT "submission_test_results_pkey" PRIMARY KEY ("id");


--
-- Name: submission_test_results submission_test_results_uniq; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."submission_test_results"
    ADD CONSTRAINT "submission_test_results_uniq" UNIQUE ("submission_id", "test_case_id");


--
-- Name: user_invites user_invites_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."user_invites"
    ADD CONSTRAINT "user_invites_pkey" PRIMARY KEY ("id");


--
-- Name: user_invites user_invites_token_hash_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."user_invites"
    ADD CONSTRAINT "user_invites_token_hash_key" UNIQUE ("token_hash");


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."users"
    ADD CONSTRAINT "users_email_key" UNIQUE ("email");


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."users"
    ADD CONSTRAINT "users_pkey" PRIMARY KEY ("id");


--
-- Name: candidate_invitation_index_candidate_id_35af7342; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_invitation_index_candidate_id_35af7342" ON "public"."candidate_invitation_index" USING "btree" ("candidate_id");


--
-- Name: candidate_invitation_index_client_id_104d85b6; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_invitation_index_client_id_104d85b6" ON "public"."candidate_invitation_index" USING "btree" ("client_id");


--
-- Name: candidate_otps_email_9bd99242; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_otps_email_9bd99242" ON "public"."candidate_otps" USING "btree" ("email");


--
-- Name: candidate_otps_email_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_otps_email_idx" ON "public"."candidate_otps" USING "btree" ("email", "created_at" DESC);


--
-- Name: candidate_sessions_candidate_id_0e721191; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_sessions_candidate_id_0e721191" ON "public"."candidate_sessions" USING "btree" ("candidate_id");


--
-- Name: candidate_sessions_refresh_token_hash_a1a32039_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "candidate_sessions_refresh_token_hash_a1a32039_like" ON "public"."candidate_sessions" USING "btree" ("refresh_token_hash" "varchar_pattern_ops");


--
-- Name: catalog_plans_code_b82e7f6d_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "catalog_plans_code_b82e7f6d_like" ON "public"."catalog_plans" USING "btree" ("code" "varchar_pattern_ops");


--
-- Name: catalog_settings_key_607bd526_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "catalog_settings_key_607bd526_like" ON "public"."catalog_settings" USING "btree" ("key" "varchar_pattern_ops");


--
-- Name: catalog_skill_aliases_skill_id_e931b7fc; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "catalog_skill_aliases_skill_id_e931b7fc" ON "public"."catalog_skill_aliases" USING "btree" ("skill_id");


--
-- Name: catalog_versions_kind_9dfed869_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "catalog_versions_kind_9dfed869_like" ON "public"."catalog_versions" USING "btree" ("kind" "varchar_pattern_ops");


--
-- Name: control_outbox_pending_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "control_outbox_pending_idx" ON "public"."control_outbox" USING "btree" ("sent_at", "created_at");


--
-- Name: django_session_expire_date_a5c62663; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "django_session_expire_date_a5c62663" ON "public"."django_session" USING "btree" ("expire_date");


--
-- Name: django_session_session_key_c0390e0f_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "django_session_session_key_c0390e0f_like" ON "public"."django_session" USING "btree" ("session_key" "varchar_pattern_ops");


--
-- Name: internal_jobs_job_id_4012dc7d_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "internal_jobs_job_id_4012dc7d_like" ON "public"."internal_jobs" USING "btree" ("job_id" "varchar_pattern_ops");


--
-- Name: report_shares_candidate_id_cd6da7cf; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "report_shares_candidate_id_cd6da7cf" ON "public"."report_shares" USING "btree" ("candidate_id");


--
-- Name: report_shares_client_id_acd07fb0; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "report_shares_client_id_acd07fb0" ON "public"."report_shares" USING "btree" ("client_id");


--
-- Name: report_shares_public_id_b86fecd8_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "report_shares_public_id_b86fecd8_like" ON "public"."report_shares" USING "btree" ("public_id" "varchar_pattern_ops");


--
-- Name: report_shares_verification_id_df4249ea; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "report_shares_verification_id_df4249ea" ON "public"."report_shares" USING "btree" ("verification_id");


--
-- Name: report_shares_verification_id_df4249ea_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "report_shares_verification_id_df4249ea_like" ON "public"."report_shares" USING "btree" ("verification_id" "varchar_pattern_ops");


--
-- Name: support_sessions_client_id_5f501cbe; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "support_sessions_client_id_5f501cbe" ON "public"."support_sessions" USING "btree" ("client_id");


--
-- Name: support_sessions_token_hash_1d9d43f2_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "support_sessions_token_hash_1d9d43f2_like" ON "public"."support_sessions" USING "btree" ("token_hash" "varchar_pattern_ops");


--
-- Name: tenancy_client_schema_name_9f342ab4_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "tenancy_client_schema_name_9f342ab4_like" ON "public"."tenancy_client" USING "btree" ("schema_name" "varchar_pattern_ops");


--
-- Name: tenancy_client_slug_a55993ab_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "tenancy_client_slug_a55993ab_like" ON "public"."tenancy_client" USING "btree" ("slug" "varchar_pattern_ops");


--
-- Name: tenancy_domain_domain_5872c729_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "tenancy_domain_domain_5872c729_like" ON "public"."tenancy_domain" USING "btree" ("domain" "varchar_pattern_ops");


--
-- Name: tenancy_domain_is_primary_f2c2e5e3; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "tenancy_domain_is_primary_f2c2e5e3" ON "public"."tenancy_domain" USING "btree" ("is_primary");


--
-- Name: tenancy_domain_tenant_id_5e325699; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX "tenancy_domain_tenant_id_5e325699" ON "public"."tenancy_domain" USING "btree" ("tenant_id");


--
-- Name: ai_jobs_created_by_id_6e0d1388; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "ai_jobs_created_by_id_6e0d1388" ON "t_demo"."ai_jobs" USING "btree" ("created_by_id");


--
-- Name: answers_attempt_id_095a235e; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "answers_attempt_id_095a235e" ON "t_demo"."answers" USING "btree" ("attempt_id");


--
-- Name: answers_question_id_1c8a95ab; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "answers_question_id_1c8a95ab" ON "t_demo"."answers" USING "btree" ("question_id");


--
-- Name: applications_jd_id_b0725c38; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "applications_jd_id_b0725c38" ON "t_demo"."applications" USING "btree" ("jd_id");


--
-- Name: applications_org_candidate_id_8b9da5d6; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "applications_org_candidate_id_8b9da5d6" ON "t_demo"."applications" USING "btree" ("org_candidate_id");


--
-- Name: applications_owner_id_cb5f31ed; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "applications_owner_id_cb5f31ed" ON "t_demo"."applications" USING "btree" ("owner_id");


--
-- Name: assessment_questions_assessment_id_cec4227b; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessment_questions_assessment_id_cec4227b" ON "t_demo"."assessment_questions" USING "btree" ("assessment_id");


--
-- Name: assessment_questions_question_id_61c0b5f3; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessment_questions_question_id_61c0b5f3" ON "t_demo"."assessment_questions" USING "btree" ("question_id");


--
-- Name: assessments_application_id_e6f39f81; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_application_id_e6f39f81" ON "t_demo"."assessments" USING "btree" ("application_id");


--
-- Name: assessments_approved_by_id_1a5ef4c2; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_approved_by_id_1a5ef4c2" ON "t_demo"."assessments" USING "btree" ("approved_by_id");


--
-- Name: assessments_created_by_id_0597f103; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_created_by_id_0597f103" ON "t_demo"."assessments" USING "btree" ("created_by_id");


--
-- Name: assessments_jd_id_b4c215bd; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_jd_id_b4c215bd" ON "t_demo"."assessments" USING "btree" ("jd_id");


--
-- Name: assessments_org_candidate_id_ef4348aa; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_org_candidate_id_ef4348aa" ON "t_demo"."assessments" USING "btree" ("org_candidate_id");


--
-- Name: assessments_template_id_1c0aa4a0; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "assessments_template_id_1c0aa4a0" ON "t_demo"."assessments" USING "btree" ("template_id");


--
-- Name: attempt_questions_assessment_question_id_071f7618; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempt_questions_assessment_question_id_071f7618" ON "t_demo"."attempt_questions" USING "btree" ("assessment_question_id");


--
-- Name: attempt_questions_attempt_id_f63f6f13; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempt_questions_attempt_id_f63f6f13" ON "t_demo"."attempt_questions" USING "btree" ("attempt_id");


--
-- Name: attempt_questions_question_id_f60d1575; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempt_questions_question_id_f60d1575" ON "t_demo"."attempt_questions" USING "btree" ("question_id");


--
-- Name: attempt_sessions_attempt_id_0a6c5f96; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempt_sessions_attempt_id_0a6c5f96" ON "t_demo"."attempt_sessions" USING "btree" ("attempt_id");


--
-- Name: attempts_assessment_id_2d544f4f; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempts_assessment_id_2d544f4f" ON "t_demo"."attempts" USING "btree" ("assessment_id");


--
-- Name: attempts_candidate_id_5680bb30; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "attempts_candidate_id_5680bb30" ON "t_demo"."attempts" USING "btree" ("candidate_id");


--
-- Name: audit_log_created_at_24c1f1be; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "audit_log_created_at_24c1f1be" ON "t_demo"."audit_log" USING "btree" ("created_at");


--
-- Name: audit_log_entity_idx; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "audit_log_entity_idx" ON "t_demo"."audit_log" USING "btree" ("entity_type", "entity_id");


--
-- Name: auth_group_name_a6ea08ec_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "auth_group_name_a6ea08ec_like" ON "t_demo"."auth_group" USING "btree" ("name" "varchar_pattern_ops");


--
-- Name: auth_group_permissions_group_id_b120cbf9; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "auth_group_permissions_group_id_b120cbf9" ON "t_demo"."auth_group_permissions" USING "btree" ("group_id");


--
-- Name: auth_group_permissions_permission_id_84c5c92e; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "auth_group_permissions_permission_id_84c5c92e" ON "t_demo"."auth_group_permissions" USING "btree" ("permission_id");


--
-- Name: auth_permission_content_type_id_2f476e4b; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "auth_permission_content_type_id_2f476e4b" ON "t_demo"."auth_permission" USING "btree" ("content_type_id");


--
-- Name: candidate_skills_org_candidate_id_49b3973b; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "candidate_skills_org_candidate_id_49b3973b" ON "t_demo"."candidate_skills" USING "btree" ("org_candidate_id");


--
-- Name: coding_submissions_attempt_id_aa96916f; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "coding_submissions_attempt_id_aa96916f" ON "t_demo"."coding_submissions" USING "btree" ("attempt_id");


--
-- Name: coding_submissions_question_id_670b8f30; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "coding_submissions_question_id_670b8f30" ON "t_demo"."coding_submissions" USING "btree" ("question_id");


--
-- Name: consents_attempt_id_79d2bc63; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "consents_attempt_id_79d2bc63" ON "t_demo"."consents" USING "btree" ("attempt_id");


--
-- Name: consents_invitation_id_f8de4438; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "consents_invitation_id_f8de4438" ON "t_demo"."consents" USING "btree" ("invitation_id");


--
-- Name: django_session_expire_date_a5c62663; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "django_session_expire_date_a5c62663" ON "t_demo"."django_session" USING "btree" ("expire_date");


--
-- Name: django_session_session_key_c0390e0f_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "django_session_session_key_c0390e0f_like" ON "t_demo"."django_session" USING "btree" ("session_key" "varchar_pattern_ops");


--
-- Name: invitations_application_id_ac85238d; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_application_id_ac85238d" ON "t_demo"."invitations" USING "btree" ("application_id");


--
-- Name: invitations_assessment_id_f59efb08; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_assessment_id_f59efb08" ON "t_demo"."invitations" USING "btree" ("assessment_id");


--
-- Name: invitations_candidate_id_068d28e4; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_candidate_id_068d28e4" ON "t_demo"."invitations" USING "btree" ("candidate_id");


--
-- Name: invitations_org_candidate_id_8b313f6d; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_org_candidate_id_8b313f6d" ON "t_demo"."invitations" USING "btree" ("org_candidate_id");


--
-- Name: invitations_reissue_of_id_151fcc01; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_reissue_of_id_151fcc01" ON "t_demo"."invitations" USING "btree" ("reissue_of_id");


--
-- Name: invitations_sent_by_id_c6d1c64a; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_sent_by_id_c6d1c64a" ON "t_demo"."invitations" USING "btree" ("sent_by_id");


--
-- Name: invitations_superseded_by_id_f4bd7c7b; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_superseded_by_id_f4bd7c7b" ON "t_demo"."invitations" USING "btree" ("superseded_by_id");


--
-- Name: invitations_token_hash_9bb1abbd_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "invitations_token_hash_9bb1abbd_like" ON "t_demo"."invitations" USING "btree" ("token_hash" "varchar_pattern_ops");


--
-- Name: jd_skills_jd_id_102ba2bf; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "jd_skills_jd_id_102ba2bf" ON "t_demo"."jd_skills" USING "btree" ("jd_id");


--
-- Name: job_descriptions_owner_id_5a82d37f; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "job_descriptions_owner_id_5a82d37f" ON "t_demo"."job_descriptions" USING "btree" ("owner_id");


--
-- Name: llm_calls_created_by_id_6e698381; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "llm_calls_created_by_id_6e698381" ON "t_demo"."llm_calls" USING "btree" ("created_by_id");


--
-- Name: llm_calls_created_idx; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "llm_calls_created_idx" ON "t_demo"."llm_calls" USING "btree" ("created_at");


--
-- Name: org_candidates_candidate_id_4bc775e2; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "org_candidates_candidate_id_4bc775e2" ON "t_demo"."org_candidates" USING "btree" ("candidate_id");


--
-- Name: org_candidates_owner_id_c2640cfe; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "org_candidates_owner_id_c2640cfe" ON "t_demo"."org_candidates" USING "btree" ("owner_id");


--
-- Name: outbox_pending_idx; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "outbox_pending_idx" ON "t_demo"."outbox" USING "btree" ("processed_at", "created_at");


--
-- Name: password_resets_token_hash_6e814b4c_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "password_resets_token_hash_6e814b4c_like" ON "t_demo"."password_resets" USING "btree" ("token_hash" "varchar_pattern_ops");


--
-- Name: password_resets_user_id_b63fc445; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "password_resets_user_id_b63fc445" ON "t_demo"."password_resets" USING "btree" ("user_id");


--
-- Name: problem_starter_codes_question_id_ef983793; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "problem_starter_codes_question_id_ef983793" ON "t_demo"."problem_starter_codes" USING "btree" ("question_id");


--
-- Name: problem_test_cases_question_id_6802dd15; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "problem_test_cases_question_id_6802dd15" ON "t_demo"."problem_test_cases" USING "btree" ("question_id");


--
-- Name: proctoring_events_att_idx; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "proctoring_events_att_idx" ON "t_demo"."proctoring_events" USING "btree" ("attempt_id", "type", "server_ts");


--
-- Name: proctoring_events_attempt_id_80e581d9; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "proctoring_events_attempt_id_80e581d9" ON "t_demo"."proctoring_events" USING "btree" ("attempt_id");


--
-- Name: proctoring_events_client_id_uniq; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE UNIQUE INDEX "proctoring_events_client_id_uniq" ON "t_demo"."proctoring_events" USING "btree" ("attempt_id", "client_event_id") WHERE (NOT (("client_event_id")::"text" = ''::"text"));


--
-- Name: question_mcq_question_id_c7a9e880; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "question_mcq_question_id_c7a9e880" ON "t_demo"."question_mcq" USING "btree" ("question_id");


--
-- Name: questions_bank_idx; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "questions_bank_idx" ON "t_demo"."questions" USING "btree" ("status", "skill_name", "type", "difficulty");


--
-- Name: questions_content_hash_2f0112e7; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "questions_content_hash_2f0112e7" ON "t_demo"."questions" USING "btree" ("content_hash");


--
-- Name: questions_content_hash_2f0112e7_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "questions_content_hash_2f0112e7_like" ON "t_demo"."questions" USING "btree" ("content_hash" "varchar_pattern_ops");


--
-- Name: questions_created_by_id_9672a6d2; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "questions_created_by_id_9672a6d2" ON "t_demo"."questions" USING "btree" ("created_by_id");


--
-- Name: questions_origin_question_id_e86091c2; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "questions_origin_question_id_e86091c2" ON "t_demo"."questions" USING "btree" ("origin_question_id");


--
-- Name: results_recommended_by_id_003fadea; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "results_recommended_by_id_003fadea" ON "t_demo"."results" USING "btree" ("recommended_by_id");


--
-- Name: results_verification_id_328ddaff_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "results_verification_id_328ddaff_like" ON "t_demo"."results" USING "btree" ("verification_id" "varchar_pattern_ops");


--
-- Name: submission_test_results_submission_id_d2f5c9ae; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "submission_test_results_submission_id_d2f5c9ae" ON "t_demo"."submission_test_results" USING "btree" ("submission_id");


--
-- Name: submission_test_results_test_case_id_4043a835; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "submission_test_results_test_case_id_4043a835" ON "t_demo"."submission_test_results" USING "btree" ("test_case_id");


--
-- Name: user_invites_invited_by_id_9b69d307; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "user_invites_invited_by_id_9b69d307" ON "t_demo"."user_invites" USING "btree" ("invited_by_id");


--
-- Name: user_invites_open_email_uniq; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE UNIQUE INDEX "user_invites_open_email_uniq" ON "t_demo"."user_invites" USING "btree" ("email") WHERE (("accepted_at" IS NULL) AND ("revoked_at" IS NULL));


--
-- Name: user_invites_token_hash_6b987614_like; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "user_invites_token_hash_6b987614_like" ON "t_demo"."user_invites" USING "btree" ("token_hash" "varchar_pattern_ops");


--
-- Name: users_created_by_id_19a92469; Type: INDEX; Schema: t_demo; Owner: -
--

CREATE INDEX "users_created_by_id_19a92469" ON "t_demo"."users" USING "btree" ("created_by_id");


--
-- Name: candidate_invitation_index candidate_invitation_candidate_id_35af7342_fk_candidate; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_invitation_index"
    ADD CONSTRAINT "candidate_invitation_candidate_id_35af7342_fk_candidate" FOREIGN KEY ("candidate_id") REFERENCES "public"."candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: candidate_invitation_index candidate_invitation_client_id_104d85b6_fk_tenancy_c; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_invitation_index"
    ADD CONSTRAINT "candidate_invitation_client_id_104d85b6_fk_tenancy_c" FOREIGN KEY ("client_id") REFERENCES "public"."tenancy_client"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: candidate_sessions candidate_sessions_candidate_id_0e721191_fk_candidates_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."candidate_sessions"
    ADD CONSTRAINT "candidate_sessions_candidate_id_0e721191_fk_candidates_id" FOREIGN KEY ("candidate_id") REFERENCES "public"."candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: catalog_skill_aliases catalog_skill_aliases_skill_id_e931b7fc_fk_catalog_skills_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."catalog_skill_aliases"
    ADD CONSTRAINT "catalog_skill_aliases_skill_id_e931b7fc_fk_catalog_skills_id" FOREIGN KEY ("skill_id") REFERENCES "public"."catalog_skills"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: report_shares report_shares_candidate_id_cd6da7cf_fk_candidates_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."report_shares"
    ADD CONSTRAINT "report_shares_candidate_id_cd6da7cf_fk_candidates_id" FOREIGN KEY ("candidate_id") REFERENCES "public"."candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: report_shares report_shares_client_id_acd07fb0_fk_tenancy_client_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."report_shares"
    ADD CONSTRAINT "report_shares_client_id_acd07fb0_fk_tenancy_client_id" FOREIGN KEY ("client_id") REFERENCES "public"."tenancy_client"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: support_sessions support_sessions_client_id_5f501cbe_fk_tenancy_client_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."support_sessions"
    ADD CONSTRAINT "support_sessions_client_id_5f501cbe_fk_tenancy_client_id" FOREIGN KEY ("client_id") REFERENCES "public"."tenancy_client"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: tenancy_domain tenancy_domain_tenant_id_5e325699_fk_tenancy_client_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY "public"."tenancy_domain"
    ADD CONSTRAINT "tenancy_domain_tenant_id_5e325699_fk_tenancy_client_id" FOREIGN KEY ("tenant_id") REFERENCES "public"."tenancy_client"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: ai_jobs ai_jobs_created_by_id_6e0d1388_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."ai_jobs"
    ADD CONSTRAINT "ai_jobs_created_by_id_6e0d1388_fk_users_id" FOREIGN KEY ("created_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: answers answers_attempt_id_095a235e_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."answers"
    ADD CONSTRAINT "answers_attempt_id_095a235e_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: answers answers_question_id_1c8a95ab_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."answers"
    ADD CONSTRAINT "answers_question_id_1c8a95ab_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_jd_id_b0725c38_fk_job_descriptions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."applications"
    ADD CONSTRAINT "applications_jd_id_b0725c38_fk_job_descriptions_id" FOREIGN KEY ("jd_id") REFERENCES "t_demo"."job_descriptions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_org_candidate_id_8b9da5d6_fk_org_candidates_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."applications"
    ADD CONSTRAINT "applications_org_candidate_id_8b9da5d6_fk_org_candidates_id" FOREIGN KEY ("org_candidate_id") REFERENCES "t_demo"."org_candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_owner_id_cb5f31ed_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."applications"
    ADD CONSTRAINT "applications_owner_id_cb5f31ed_fk_users_id" FOREIGN KEY ("owner_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessment_proctoring assessment_proctoring_assessment_id_108a1185_fk_assessments_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_proctoring"
    ADD CONSTRAINT "assessment_proctoring_assessment_id_108a1185_fk_assessments_id" FOREIGN KEY ("assessment_id") REFERENCES "t_demo"."assessments"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessment_questions assessment_questions_assessment_id_cec4227b_fk_assessments_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_questions"
    ADD CONSTRAINT "assessment_questions_assessment_id_cec4227b_fk_assessments_id" FOREIGN KEY ("assessment_id") REFERENCES "t_demo"."assessments"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessment_questions assessment_questions_question_id_61c0b5f3_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessment_questions"
    ADD CONSTRAINT "assessment_questions_question_id_61c0b5f3_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_application_id_e6f39f81_fk_applications_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_application_id_e6f39f81_fk_applications_id" FOREIGN KEY ("application_id") REFERENCES "t_demo"."applications"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_approved_by_id_1a5ef4c2_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_approved_by_id_1a5ef4c2_fk_users_id" FOREIGN KEY ("approved_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_created_by_id_0597f103_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_created_by_id_0597f103_fk_users_id" FOREIGN KEY ("created_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_jd_id_b4c215bd_fk_job_descriptions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_jd_id_b4c215bd_fk_job_descriptions_id" FOREIGN KEY ("jd_id") REFERENCES "t_demo"."job_descriptions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_org_candidate_id_ef4348aa_fk_org_candidates_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_org_candidate_id_ef4348aa_fk_org_candidates_id" FOREIGN KEY ("org_candidate_id") REFERENCES "t_demo"."org_candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: assessments assessments_template_id_1c0aa4a0_fk_assessments_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."assessments"
    ADD CONSTRAINT "assessments_template_id_1c0aa4a0_fk_assessments_id" FOREIGN KEY ("template_id") REFERENCES "t_demo"."assessments"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempt_questions attempt_questions_assessment_question__071f7618_fk_assessmen; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_assessment_question__071f7618_fk_assessmen" FOREIGN KEY ("assessment_question_id") REFERENCES "t_demo"."assessment_questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempt_questions attempt_questions_attempt_id_f63f6f13_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_attempt_id_f63f6f13_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempt_questions attempt_questions_question_id_f60d1575_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_questions"
    ADD CONSTRAINT "attempt_questions_question_id_f60d1575_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempt_sessions attempt_sessions_attempt_id_0a6c5f96_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempt_sessions"
    ADD CONSTRAINT "attempt_sessions_attempt_id_0a6c5f96_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempts attempts_assessment_id_2d544f4f_fk_assessments_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempts"
    ADD CONSTRAINT "attempts_assessment_id_2d544f4f_fk_assessments_id" FOREIGN KEY ("assessment_id") REFERENCES "t_demo"."assessments"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: attempts attempts_invitation_id_01903afa_fk_invitations_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."attempts"
    ADD CONSTRAINT "attempts_invitation_id_01903afa_fk_invitations_id" FOREIGN KEY ("invitation_id") REFERENCES "t_demo"."invitations"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_group_permissions auth_group_permissio_permission_id_84c5c92e_fk_auth_perm; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group_permissions"
    ADD CONSTRAINT "auth_group_permissio_permission_id_84c5c92e_fk_auth_perm" FOREIGN KEY ("permission_id") REFERENCES "t_demo"."auth_permission"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_group_permissions auth_group_permissions_group_id_b120cbf9_fk_auth_group_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_group_permissions"
    ADD CONSTRAINT "auth_group_permissions_group_id_b120cbf9_fk_auth_group_id" FOREIGN KEY ("group_id") REFERENCES "t_demo"."auth_group"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: auth_permission auth_permission_content_type_id_2f476e4b_fk_django_co; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."auth_permission"
    ADD CONSTRAINT "auth_permission_content_type_id_2f476e4b_fk_django_co" FOREIGN KEY ("content_type_id") REFERENCES "t_demo"."django_content_type"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: candidate_skills candidate_skills_org_candidate_id_49b3973b_fk_org_candidates_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."candidate_skills"
    ADD CONSTRAINT "candidate_skills_org_candidate_id_49b3973b_fk_org_candidates_id" FOREIGN KEY ("org_candidate_id") REFERENCES "t_demo"."org_candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: coding_problems coding_problems_question_id_2d7262c9_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_problems"
    ADD CONSTRAINT "coding_problems_question_id_2d7262c9_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: coding_submissions coding_submissions_attempt_id_aa96916f_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_submissions"
    ADD CONSTRAINT "coding_submissions_attempt_id_aa96916f_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: coding_submissions coding_submissions_question_id_670b8f30_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."coding_submissions"
    ADD CONSTRAINT "coding_submissions_question_id_670b8f30_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: consents consents_attempt_id_79d2bc63_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."consents"
    ADD CONSTRAINT "consents_attempt_id_79d2bc63_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: consents consents_invitation_id_f8de4438_fk_invitations_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."consents"
    ADD CONSTRAINT "consents_invitation_id_f8de4438_fk_invitations_id" FOREIGN KEY ("invitation_id") REFERENCES "t_demo"."invitations"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_application_id_ac85238d_fk_applications_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_application_id_ac85238d_fk_applications_id" FOREIGN KEY ("application_id") REFERENCES "t_demo"."applications"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_assessment_id_f59efb08_fk_assessments_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_assessment_id_f59efb08_fk_assessments_id" FOREIGN KEY ("assessment_id") REFERENCES "t_demo"."assessments"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_org_candidate_id_8b313f6d_fk_org_candidates_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_org_candidate_id_8b313f6d_fk_org_candidates_id" FOREIGN KEY ("org_candidate_id") REFERENCES "t_demo"."org_candidates"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_reissue_of_id_151fcc01_fk_invitations_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_reissue_of_id_151fcc01_fk_invitations_id" FOREIGN KEY ("reissue_of_id") REFERENCES "t_demo"."invitations"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_sent_by_id_c6d1c64a_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_sent_by_id_c6d1c64a_fk_users_id" FOREIGN KEY ("sent_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: invitations invitations_superseded_by_id_f4bd7c7b_fk_invitations_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."invitations"
    ADD CONSTRAINT "invitations_superseded_by_id_f4bd7c7b_fk_invitations_id" FOREIGN KEY ("superseded_by_id") REFERENCES "t_demo"."invitations"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jd_skills jd_skills_jd_id_102ba2bf_fk_job_descriptions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."jd_skills"
    ADD CONSTRAINT "jd_skills_jd_id_102ba2bf_fk_job_descriptions_id" FOREIGN KEY ("jd_id") REFERENCES "t_demo"."job_descriptions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: job_descriptions job_descriptions_owner_id_5a82d37f_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."job_descriptions"
    ADD CONSTRAINT "job_descriptions_owner_id_5a82d37f_fk_users_id" FOREIGN KEY ("owner_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: llm_calls llm_calls_created_by_id_6e698381_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."llm_calls"
    ADD CONSTRAINT "llm_calls_created_by_id_6e698381_fk_users_id" FOREIGN KEY ("created_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: org_candidates org_candidates_owner_id_c2640cfe_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."org_candidates"
    ADD CONSTRAINT "org_candidates_owner_id_c2640cfe_fk_users_id" FOREIGN KEY ("owner_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: password_resets password_resets_user_id_b63fc445_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."password_resets"
    ADD CONSTRAINT "password_resets_user_id_b63fc445_fk_users_id" FOREIGN KEY ("user_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: problem_starter_codes problem_starter_codes_question_id_ef983793_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."problem_starter_codes"
    ADD CONSTRAINT "problem_starter_codes_question_id_ef983793_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: problem_test_cases problem_test_cases_question_id_6802dd15_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."problem_test_cases"
    ADD CONSTRAINT "problem_test_cases_question_id_6802dd15_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: proctoring_events proctoring_events_attempt_id_80e581d9_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."proctoring_events"
    ADD CONSTRAINT "proctoring_events_attempt_id_80e581d9_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: question_mcq question_mcq_question_id_c7a9e880_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."question_mcq"
    ADD CONSTRAINT "question_mcq_question_id_c7a9e880_fk_questions_id" FOREIGN KEY ("question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: questions questions_created_by_id_9672a6d2_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."questions"
    ADD CONSTRAINT "questions_created_by_id_9672a6d2_fk_users_id" FOREIGN KEY ("created_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: questions questions_origin_question_id_e86091c2_fk_questions_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."questions"
    ADD CONSTRAINT "questions_origin_question_id_e86091c2_fk_questions_id" FOREIGN KEY ("origin_question_id") REFERENCES "t_demo"."questions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: results results_attempt_id_58c6df4c_fk_attempts_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."results"
    ADD CONSTRAINT "results_attempt_id_58c6df4c_fk_attempts_id" FOREIGN KEY ("attempt_id") REFERENCES "t_demo"."attempts"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: results results_recommended_by_id_003fadea_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."results"
    ADD CONSTRAINT "results_recommended_by_id_003fadea_fk_users_id" FOREIGN KEY ("recommended_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: submission_test_results submission_test_resu_submission_id_d2f5c9ae_fk_coding_su; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."submission_test_results"
    ADD CONSTRAINT "submission_test_resu_submission_id_d2f5c9ae_fk_coding_su" FOREIGN KEY ("submission_id") REFERENCES "t_demo"."coding_submissions"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: submission_test_results submission_test_resu_test_case_id_4043a835_fk_problem_t; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."submission_test_results"
    ADD CONSTRAINT "submission_test_resu_test_case_id_4043a835_fk_problem_t" FOREIGN KEY ("test_case_id") REFERENCES "t_demo"."problem_test_cases"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: user_invites user_invites_invited_by_id_9b69d307_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."user_invites"
    ADD CONSTRAINT "user_invites_invited_by_id_9b69d307_fk_users_id" FOREIGN KEY ("invited_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- Name: users users_created_by_id_19a92469_fk_users_id; Type: FK CONSTRAINT; Schema: t_demo; Owner: -
--

ALTER TABLE ONLY "t_demo"."users"
    ADD CONSTRAINT "users_created_by_id_19a92469_fk_users_id" FOREIGN KEY ("created_by_id") REFERENCES "t_demo"."users"("id") DEFERRABLE INITIALLY DEFERRED;


--
-- PostgreSQL database dump complete
--



-- ---------------------------------------------------------------------
-- make sure the application role owns everything it needs to migrate later
-- (no-op when this file was run as pmx_app)
-- ---------------------------------------------------------------------
DO $$
DECLARE s text;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pmx_app') AND current_user <> 'pmx_app' THEN
    FOR s IN SELECT nspname FROM pg_namespace WHERE nspname = 'public' OR nspname LIKE 't\_%' LOOP
      EXECUTE format('GRANT ALL ON SCHEMA %I TO pmx_app', s);
      EXECUTE format('GRANT ALL ON ALL TABLES IN SCHEMA %I TO pmx_app', s);
      EXECUTE format('GRANT ALL ON ALL SEQUENCES IN SCHEMA %I TO pmx_app', s);
    END LOOP;
  END IF;
END$$;
