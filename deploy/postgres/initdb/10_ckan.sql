-- 10_ckan.sql: the CKAN system-of-record database (architecture.md 1.2).
--
-- One cluster holds three databases: ckan (this file), datastore (20) and
-- rewi_evidence (30). Each has its own owner role so that a credential leaked
-- from one service cannot read another service's database.
--
-- Run by the postgis image's entrypoint on first start (empty pg_data volume),
-- as the superuser, with ON_ERROR_STOP. Every statement is written to be
-- re-runnable so deploy/bin/db-bootstrap.sh can apply the same files to an
-- existing cluster (password rotation, the PG16 fallback restore).

\set ON_ERROR_STOP on

\set env_name CKAN_DB_PASSWORD
\ir lib/require_password.psql

SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ckan') AS rewi_create \gset
\if :rewi_create
CREATE ROLE ckan LOGIN PASSWORD :'pw';
\else
ALTER ROLE ckan WITH LOGIN PASSWORD :'pw';
\endif

SELECT NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'ckan') AS rewi_create \gset
\if :rewi_create
CREATE DATABASE ckan OWNER ckan ENCODING 'UTF8' TEMPLATE template0;
\endif

-- PostgreSQL grants CONNECT to PUBLIC by default. Revoke it so the datastore
-- and warehouse roles cannot even open a session on the CKAN database.
REVOKE ALL ON DATABASE ckan FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE ckan TO ckan;

\unset pw
