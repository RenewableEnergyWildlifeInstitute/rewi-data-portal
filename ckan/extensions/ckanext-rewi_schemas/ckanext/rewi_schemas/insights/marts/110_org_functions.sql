-- 110_org_functions.sql: what the organization dashboard reads about one
-- organization (R23; architecture.md 10.2-10.3).
--
-- SECURITY DEFINER functions owned by wh_owner, executable by wh_mart only:
-- wh_mart has no grant on lineage.* or the fact tables, and must not get
-- one. CKAN checks that the caller is a member of the organization (or a
-- sysadmin) before it calls them (auth.rewi_org_dashboard); the functions
-- themselves return that organization's rows only.
--
--   mart.org_load_status(org)        latest Warehouse load per dataset,
--                                    with its contribution and embargo
--                                    (catalog.is_embargoed / catalog.loadable,
--                                    migration wh0004)
--   mart.org_row_counts(org)         rows of the current load per dataset
--                                    and table, plus unvalidated files
--   mart.org_unresolved_facility(org) open facility keys to review
--
-- Row counts come from lineage.load_run.row_counts of the current
-- (succeeded) load, which the loader writes as it replaces a dataset's
-- rows, so the dashboard never counts millions of GPS fixes per view.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP FUNCTION IF EXISTS mart.org_load_status(uuid) CASCADE;
CREATE FUNCTION mart.org_load_status(org uuid)
RETURNS TABLE (
    package_id uuid,
    package_name text,
    title text,
    package_type text,
    access_tier text,
    allow_aggregate_use boolean,
    validation_status text,
    load_id bigint,
    status text,
    fingerprint text,
    started_at timestamptz,
    finished_at timestamptz,
    row_counts jsonb,
    n_warnings integer,
    triggered_by text,
    current_load_id bigint,
    current_loaded_at timestamptz,
    embargo_until date,
    contributed boolean,
    embargoed boolean,
    loadable boolean,
    in_warehouse boolean
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT p.id, p.name, p.title, p.package_type, p.access_tier, p.allow_aggregate_use,
       p.validation_status,
       lr.load_id, lr.status, lr.fingerprint, lr.started_at, lr.finished_at, lr.row_counts,
       CASE WHEN jsonb_typeof(lr.warnings) = 'array'
            THEN jsonb_array_length(lr.warnings) ELSE 0 END,
       lr.triggered_by,
       cur.load_id, cur.finished_at,
       p.embargo_until,
       coalesce(p.allow_aggregate_use, false),
       catalog.is_embargoed(p.embargo_until),
       catalog.loadable(p.allow_aggregate_use, p.embargo_until, p.validation_status),
       -- What the marts count (catalog.v_warehouse_package): a current
       -- load of a contributed dataset that is not under embargo.
       cur.load_id IS NOT NULL AND coalesce(p.allow_aggregate_use, false)
           AND NOT catalog.is_embargoed(p.embargo_until)
  FROM catalog.package p
  LEFT JOIN LATERAL (
       SELECT r.* FROM lineage.load_run r
        WHERE r.package_id = p.id ORDER BY r.load_id DESC LIMIT 1) lr ON true
  LEFT JOIN LATERAL (
       SELECT r.load_id, r.finished_at FROM lineage.load_run r
        WHERE r.package_id = p.id AND r.status = 'succeeded'
        ORDER BY r.load_id DESC LIMIT 1) cur ON true
 WHERE p.owner_org_id = $1 AND p.state = 'active' AND p.type = 'dataset'
 ORDER BY lr.started_at DESC NULLS LAST, p.name;
$fn$;

DROP FUNCTION IF EXISTS mart.org_row_counts(uuid) CASCADE;
CREATE FUNCTION mart.org_row_counts(org uuid)
RETURNS TABLE (package_id uuid, measure text, value bigint)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT r.package_id, kv.key, CASE WHEN kv.value ~ '^[0-9]+$' THEN kv.value::bigint ELSE 0 END
  FROM lineage.load_run r
  JOIN catalog.package p ON p.id = r.package_id
 CROSS JOIN LATERAL jsonb_each_text(
       CASE WHEN jsonb_typeof(r.row_counts) = 'object' THEN r.row_counts ELSE '{}'::jsonb END) kv
 WHERE r.status = 'succeeded' AND p.owner_org_id = $1 AND p.state = 'active'
   AND kv.key NOT LIKE 'staging.%'
UNION ALL
SELECT b.package_id, 'unvalidated_files', count(*)
  FROM lineage.unvalidated_blob b
  JOIN catalog.package p ON p.id = b.package_id
 WHERE p.owner_org_id = $1 AND p.state = 'active'
 GROUP BY b.package_id;
$fn$;

DROP FUNCTION IF EXISTS mart.org_unresolved_facility(uuid) CASCADE;
CREATE FUNCTION mart.org_unresolved_facility(org uuid)
RETURNS TABLE (
    package_id uuid,
    package_name text,
    role text,
    value text,
    n_rows integer,
    suggested_facility_code text,
    created_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
SELECT u.package_id, p.name, u.role, u.value, u.n_rows, f.facility_code, u.created_at
  FROM lineage.unresolved_facility u
  JOIN catalog.package p ON p.id = u.package_id
  LEFT JOIN core.facility f ON f.facility_id = u.suggested_facility_id
 WHERE coalesce(u.owner_org_id, p.owner_org_id) = $1
   AND p.state = 'active'
   AND u.status = 'open'
 ORDER BY u.n_rows DESC, p.name, u.value;
$fn$;

REVOKE ALL ON FUNCTION mart.org_load_status(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION mart.org_row_counts(uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION mart.org_unresolved_facility(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION mart.org_load_status(uuid),
                          mart.org_row_counts(uuid),
                          mart.org_unresolved_facility(uuid) TO wh_mart;
