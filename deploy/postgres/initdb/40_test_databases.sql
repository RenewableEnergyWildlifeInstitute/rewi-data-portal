-- 40_test_databases.sql: throwaway databases for pytest-ckan (dev and CI only).
--
-- Created only when REWI_CREATE_TEST_DBS=true, which deploy/compose.dev.yaml
-- and .github/workflows/ci.yml set and production never does. Tests then point
-- CKAN_SQLALCHEMY_URL & co. at *_test so a test run's clean_db fixture cannot
-- wipe the development portal. Owners mirror the real databases so permission
-- bugs show up in tests too.

\set ON_ERROR_STOP on

\unset rewi_test_dbs
\getenv rewi_test_dbs REWI_CREATE_TEST_DBS
\if :{?rewi_test_dbs}
\else
\set rewi_test_dbs false
\endif

\if :rewi_test_dbs
\echo 'REWI_CREATE_TEST_DBS=true: creating ckan_test, datastore_test, rewi_evidence_test'

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'ckan_test') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE ckan_test OWNER ckan ENCODING 'UTF8' TEMPLATE template0;
\endif
REVOKE ALL ON DATABASE ckan_test FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE ckan_test TO ckan;

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'datastore_test') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE datastore_test OWNER datastore_rw ENCODING 'UTF8' TEMPLATE template0;
\endif
REVOKE ALL ON DATABASE datastore_test FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE datastore_test TO datastore_rw;
GRANT CONNECT ON DATABASE datastore_test TO datastore_ro, ckan;

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'rewi_evidence_test') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE rewi_evidence_test OWNER wh_owner ENCODING 'UTF8' TEMPLATE template0;
\endif
REVOKE ALL ON DATABASE rewi_evidence_test FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE rewi_evidence_test TO wh_owner;
GRANT CONNECT ON DATABASE rewi_evidence_test
    TO wh_loader, wh_mart, wh_dossier, wh_app, wh_trainer, wh_analyst,
       wh_analyst_ext, wh_provisioner;
GRANT TEMPORARY ON DATABASE rewi_evidence_test TO wh_loader;

-- A stand-in for a REWI staff login (add-analyst.sh), so the tests can prove
-- the gatekeeper refuses to touch one. No password: it cannot log in.
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wha_test_staff') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wha_test_staff LOGIN IN ROLE wh_analyst;
\endif

\connect rewi_evidence_test
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
\ir lib/gatekeeper.psql
\connect datastore_test
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT CREATE, USAGE ON SCHEMA public TO datastore_rw, ckan;
GRANT USAGE ON SCHEMA public TO datastore_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE datastore_rw IN SCHEMA public
    GRANT SELECT ON TABLES TO datastore_ro;
\connect postgres
\else
\echo 'REWI_CREATE_TEST_DBS is not true: skipping test databases'
\endif
