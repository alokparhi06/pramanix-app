-- =====================================================================
-- Pramanix upgrade 02: per-organisation email delivery (Settings -> Email delivery)
--
-- Adds table smtp_config to EVERY client schema (each schema that has org_settings)
-- and records Django migration org.0002_smtp_config there. Safe to run more than once.
--
-- Run on an EXISTING database that was set up with 01_pramanix_schema.sql, connected as pmx_app:
--   psql -h localhost -p 5432 -U pmx_app -d pmx_tenants -v ON_ERROR_STOP=1 -f 02_add_smtp_config.sql
-- (Fresh installs: 01_pramanix_schema.sql will include this table after it is regenerated.)
-- =====================================================================

DO $$
DECLARE
    s text;
BEGIN
    FOR s IN
        SELECT table_schema FROM information_schema.tables
        WHERE table_name = 'org_settings' AND table_schema <> 'public'
        ORDER BY table_schema
    LOOP
        EXECUTE format($ddl$
            CREATE TABLE IF NOT EXISTS %1$I.smtp_config (
                created_at           timestamp with time zone DEFAULT statement_timestamp() NOT NULL,
                updated_at           timestamp with time zone DEFAULT statement_timestamp() NOT NULL,
                id                   smallint NOT NULL,
                mode                 character varying(20)  NOT NULL,
                host                 character varying(255) NOT NULL,
                port                 integer NOT NULL,
                security             character varying(10)  NOT NULL,
                username             character varying(255) NOT NULL,
                password_enc         text NOT NULL,
                from_email           character varying(254) NOT NULL,
                from_name            character varying(120) NOT NULL,
                reply_to             character varying(254) NOT NULL,
                fallback_to_platform boolean NOT NULL,
                last_tested_at       timestamp with time zone,
                last_test_ok         boolean,
                last_test_message    character varying(500) NOT NULL,
                CONSTRAINT smtp_config_pkey PRIMARY KEY (id),
                CONSTRAINT smtp_config_id_check CHECK (id >= 0),
                CONSTRAINT smtp_config_port_check CHECK (port >= 0),
                CONSTRAINT smtp_config_singleton_chk CHECK (id = 1),
                CONSTRAINT smtp_config_mode_chk CHECK (mode IN ('platform', 'custom', 'off')),
                CONSTRAINT smtp_config_security_chk CHECK (security IN ('starttls', 'ssl', 'none'))
            )$ddl$, s);

        EXECUTE format($m$
            INSERT INTO %1$I.django_migrations (app, name, applied)
            SELECT 'org', '0002_smtp_config', statement_timestamp()
            WHERE NOT EXISTS (SELECT 1 FROM %1$I.django_migrations
                              WHERE app = 'org' AND name = '0002_smtp_config')$m$, s);

        RAISE NOTICE 'smtp_config ready in schema %', s;
    END LOOP;
END
$$;
