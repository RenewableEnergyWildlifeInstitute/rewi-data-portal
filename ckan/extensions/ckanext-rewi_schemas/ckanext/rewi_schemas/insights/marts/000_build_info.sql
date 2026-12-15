-- 000_build_info.sql: what the marts were built from (architecture.md 10.1).
--
-- Every file in this folder is applied, in name order, in one transaction by
-- `ckan rewi-insights refresh-marts --recreate` (insights/marts.py), as
-- wh_owner and outside alembic. Each file drops and recreates its own
-- objects, so applying the set twice gives the same result. Placeholders
-- in double braces are filled from rewi.insights.* before the SQL runs.
--
-- Header lines "-- rewi-mart: <name>" list the materialized views a file
-- creates; refresh_marts() refreshes them CONCURRENTLY in file order, which
-- is their dependency order.
--
-- mart.build_info holds the hash of the rendered templates and the
-- thresholds. refresh_marts() recreates everything when the hash differs
-- (new code, or changed thresholds), so a deployment never serves marts
-- built by older SQL. The web shows refreshed_at as "data as of".

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP TABLE IF EXISTS mart.build_info CASCADE;
CREATE TABLE mart.build_info (
    id integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    sql_hash text NOT NULL,
    min_studies integer NOT NULL,
    min_owners integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    refreshed_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO mart.build_info (sql_hash, min_studies, min_owners)
VALUES ('{{sql_hash}}', {{min_studies}}, {{min_owners}});

COMMENT ON TABLE mart.build_info IS
    'Hash and 5/3 thresholds of the SQL the marts were built from (component insights).';

-- Readable by the web and the apps (default privileges grant it too; stated
-- here so the marts never depend on them).
GRANT SELECT ON mart.build_info TO wh_mart, wh_app, wh_analyst_ext;
