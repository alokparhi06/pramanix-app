-- =====================================================================
-- Pramanix tenant install - step 0: role and database      (generated 2026-11-27 22:40)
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
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pmx_tenants')\gexec

\connect pmx_tenants
-- extensions need superuser; the app only uses them
CREATE EXTENSION IF NOT EXISTS citext;
-- pgvector is optional on this version of the schema (embeddings are double precision[]):
-- CREATE EXTENSION IF NOT EXISTS vector;
GRANT ALL ON SCHEMA public TO pmx_app;
ALTER SCHEMA public OWNER TO pmx_app;
