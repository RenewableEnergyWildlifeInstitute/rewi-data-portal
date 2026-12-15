-- 30_evidence.sql: the REWI Wildlife Evidence Warehouse database, rewi_evidence
-- (architecture.md 1.1-1.4, requirement R3).
--
-- Scope of this file is deliberately narrow: the database, its extensions and
-- the role set. Schemas, tables, row-level security and every GRANT on them
-- belong to component `warehouse`, which applies them with alembic as
-- wh_owner (`ckan rewi-warehouse upgrade`). Keeping DDL out of initdb means a
-- schema change never requires recreating the cluster.
--
-- Roles (architecture.md 1.4):
--   wh_owner    owns the database and therefore every schema alembic creates
--   wh_loader   ckan-worker-evidence: DML on the domain schemas
--   wh_mart     CKAN web: mart.* and core.v_facility_public
--   wh_dossier  CKAN web, sysadmin dossier page: two SECURITY DEFINER functions
--   wh_app      Shiny apps: aggregates, sim.*, covariates.*; no fact tables
--   wh_trainer  r-batch: mart.sim_training_set, sim.*, covariates.*
--   wh_analyst  NOLOGIN group for the R3 "superuser query". Named logins
--               (wha_<name>) are added with deploy/bin/add-analyst.sh.
--   wh_analyst_ext  NOLOGIN group of outside analysts (Warehouse access
--               requests, architecture.md 6.7): row security limits it to the
--               packages of each login's grant (migration wh0007).
--               wh_analyst is a member, so REWI staff lose nothing.
--   wh_gatekeeper  NOLOGIN, CREATEROLE, ADMIN on wh_analyst_ext: owns the
--               SECURITY DEFINER functions of lib/gatekeeper.psql and nothing
--               else. It cannot use wh_analyst_ext's privileges (INHERIT and
--               SET false) and holds ADMIN only on the logins it created.
--   wh_provisioner  ckan-worker-evidence and ckan-cron: EXECUTE on the four
--               gatekeeper functions, nothing else.

\set ON_ERROR_STOP on

-- One block per LOGIN role. psql has no loops over variables, so the block is
-- repeated; each reads its own *_PASSWORD variable from the db container env.

\set env_name WH_OWNER_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_owner') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_owner LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_owner WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_LOADER_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_loader') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_loader LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_loader WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_MART_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_mart') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_mart LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_mart WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_DOSSIER_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_dossier') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_dossier LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_dossier WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_APP_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_app') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_app LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_app WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_TRAINER_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_trainer') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_trainer LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_trainer WITH LOGIN PASSWORD :'pw';
\endif

\set env_name WH_PROVISIONER_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_provisioner') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_provisioner LOGIN PASSWORD :'pw';
\else
ALTER ROLE wh_provisioner WITH LOGIN PASSWORD :'pw';
\endif
\unset pw

-- The analyst group never logs in itself; named members do.
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_analyst') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_analyst NOLOGIN;
\endif

-- Outside analysts (architecture.md 1.4, 6.7). Their logins are created and
-- dropped only through the gatekeeper functions (lib/gatekeeper.psql).
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_analyst_ext') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_analyst_ext NOLOGIN;
\endif
ALTER ROLE wh_analyst_ext NOLOGIN NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- REWI staff keep everything: their own policies (analyst_read) still apply.
GRANT wh_analyst_ext TO wh_analyst;

SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wh_gatekeeper') AS rewi_create \gset
\if :rewi_create
CREATE ROLE wh_gatekeeper NOLOGIN CREATEROLE;
\endif
ALTER ROLE wh_gatekeeper NOLOGIN CREATEROLE NOCREATEDB NOBYPASSRLS;
-- ADMIN to put new logins into wh_analyst_ext, but not its privileges.
GRANT wh_analyst_ext TO wh_gatekeeper WITH ADMIN OPTION, INHERIT FALSE, SET FALSE;
-- wha_drop ends the sessions of the login it drops.
GRANT pg_signal_backend TO wh_gatekeeper;

-- The provisioner can do nothing but call the gatekeeper functions.
ALTER ROLE wh_provisioner NOCREATEDB NOCREATEROLE NOBYPASSRLS;
ALTER ROLE wh_provisioner SET search_path = pg_catalog;
ALTER ROLE wh_provisioner SET statement_timeout = '60s';

-- Session limits that hold even if application code forgets them.
-- The dossier page promises statement_timeout = 30s (architecture.md 1.5).
ALTER ROLE wh_dossier SET statement_timeout = '30s';
-- Web and app roles only ever read; make an accidental write fail loudly.
ALTER ROLE wh_mart SET default_transaction_read_only = on;
ALTER ROLE wh_dossier SET default_transaction_read_only = on;
ALTER ROLE wh_app SET default_transaction_read_only = on;
-- Shiny sessions are long-lived; keep a stuck query from pinning a backend.
ALTER ROLE wh_app SET statement_timeout = '60s';

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'rewi_evidence') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE rewi_evidence OWNER wh_owner ENCODING 'UTF8' TEMPLATE template0;
\endif
-- Ownership must be wh_owner even when an operator pre-created the database.
ALTER DATABASE rewi_evidence OWNER TO wh_owner;

REVOKE ALL ON DATABASE rewi_evidence FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE rewi_evidence TO wh_owner;
GRANT CONNECT ON DATABASE rewi_evidence
    TO wh_loader, wh_mart, wh_dossier, wh_app, wh_trainer, wh_analyst,
       wh_analyst_ext, wh_provisioner;
-- Mappings may stage intermediate results in TEMP tables inside the load
-- transaction (they vanish on rollback, unlike staging.r<load_id>_* tables).
GRANT TEMPORARY ON DATABASE rewi_evidence TO wh_loader;

\connect rewi_evidence
-- Extensions need superuser, so they are the one piece of DDL done here.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- PG15+ already withholds CREATE on public from PUBLIC; state it explicitly so
-- the PG16 fallback image behaves the same and nobody but wh_owner creates
-- objects outside alembic.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- The only role-management code that is not superuser work: outside
-- analysts' logins (schema gatekeeper, owned by wh_gatekeeper).
\ir lib/gatekeeper.psql
\connect postgres
