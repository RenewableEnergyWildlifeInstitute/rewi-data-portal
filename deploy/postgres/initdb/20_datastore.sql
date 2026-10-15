-- 20_datastore.sql: the CKAN DataStore database (architecture.md 1.2).
--
-- The DataStore is only the per-resource preview/API store filled by xloader;
-- it is NOT the Warehouse. Two roles, as CKAN expects:
--   datastore_rw  write_url: owns the database, so it owns the public schema
--                 (PG15+ gives public to pg_database_owner);
--   datastore_ro  read_url: SELECT only, used by datastore_search_sql paths.
--
-- The rest of `ckan datastore set-permissions` (the _table_metadata view and
-- the full-text trigger function) is CKAN-version-specific SQL, so it is not
-- copied here. `make up` / `make upgrade` pipe the live CKAN's output into psql
-- as superuser (deploy/bin/datastore-permissions.sh), the upstream-documented
-- way. It cannot run as datastore_rw: the script also revokes CONNECT on the
-- ckan database, which only ckan's owner or a superuser may do.

\set ON_ERROR_STOP on

\set env_name DATASTORE_RW_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datastore_rw') AS rewi_create \gset
\if :rewi_create
CREATE ROLE datastore_rw LOGIN PASSWORD :'pw';
\else
ALTER ROLE datastore_rw WITH LOGIN PASSWORD :'pw';
\endif

\set env_name DATASTORE_RO_PASSWORD
\ir lib/require_password.psql
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datastore_ro') AS rewi_create \gset
\if :rewi_create
CREATE ROLE datastore_ro LOGIN PASSWORD :'pw';
\else
ALTER ROLE datastore_ro WITH LOGIN PASSWORD :'pw';
\endif
\unset pw

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'datastore') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE datastore OWNER datastore_rw ENCODING 'UTF8' TEMPLATE template0;
\endif

REVOKE ALL ON DATABASE datastore FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE datastore TO datastore_rw;
GRANT CONNECT ON DATABASE datastore TO datastore_ro;
-- set-permissions grants the main CKAN user CREATE/USAGE on the datastore's
-- public schema; give it CONNECT so that grant is usable, as upstream assumes.
GRANT CONNECT ON DATABASE datastore TO ckan;

-- Apply the read-only lockdown once here as superuser too, so it holds even
-- before the first CKAN start (prerun.py repeats it as datastore_rw).
\connect datastore
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT CREATE, USAGE ON SCHEMA public TO datastore_rw;
GRANT CREATE, USAGE ON SCHEMA public TO ckan;
GRANT USAGE ON SCHEMA public TO datastore_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE datastore_rw IN SCHEMA public
    GRANT SELECT ON TABLES TO datastore_ro;
\connect postgres
