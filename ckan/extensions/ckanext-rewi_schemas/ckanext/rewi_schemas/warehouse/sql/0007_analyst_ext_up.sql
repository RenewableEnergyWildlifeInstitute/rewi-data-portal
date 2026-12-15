-- 0007_analyst_ext_up.sql: outside analysts in the Evidence Warehouse
-- (architecture.md 1.4 and 6.7; client decisions 2026-12-15). Applied by the
-- alembic revision wh0007_analyst_ext as wh_owner.
--
-- The roles wh_analyst_ext, wh_gatekeeper and wh_provisioner and the
-- gatekeeper functions come from deploy/postgres/initdb (cluster-wide,
-- superuser work). This revision gives wh_analyst_ext what it may read:
--
--   * every fact table (each table with the analyst_read policy, gps_fix
--     partitions included) gets a third policy, analyst_ext_read TO
--     wh_analyst_ext, limited to the packages of the login's grant:
--     catalog.ext_package_ids(). core.facility also shows reference
--     facilities, which belong to no package;
--   * a grant's packages: contributed, not under embargo, active datasets with
--     a current load that match the grant's scope (package types,
--     organizations, states, species, years; an empty field means all):
--     catalog.ext_package_ids_for(scope). Species and years are compared at
--     package level (catalog.package.taxa, temporal_start/end);
--   * the scope of each login is in catalog.ext_grant_scope, written only by
--     the gatekeeper functions (wh_gatekeeper);
--   * catalog: views only (v_ext_package, v_ext_organization, v_ext_citation,
--     v_ext_paper), which withhold the names of Private datasets and hidden
--     organizations; catalog.package gets row security (the effort views
--     read it with the caller's rights) and a two-column grant;
--   * core reference tables, literature (paper_dataset through a filtering
--     view), effort views and the aggregate marts (granted by the mart SQL of
--     component insights). Not lineage, staging, sim, covariates or the
--     dossier functions.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

-- ---------------------------------------------------------------------------
-- Hidden organizations (access/hidden_orgs.py), mirrored by the catalog sync
-- ---------------------------------------------------------------------------
ALTER TABLE catalog.organization ADD COLUMN hidden boolean NOT NULL DEFAULT false;

-- ---------------------------------------------------------------------------
-- Grant scopes
-- ---------------------------------------------------------------------------
CREATE TABLE catalog.ext_grant_scope (
    role_name text PRIMARY KEY CHECK (role_name ~ '^wha_[a-z][a-z0-9_]{0,39}$'),
    grant_id text NOT NULL,
    scope jsonb NOT NULL CHECK (jsonb_typeof(scope) = 'object'),
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE catalog.ext_grant_scope IS
    'Scope of each outside analyst login (architecture.md 6.7); written only by the gatekeeper functions.';
-- The default privileges of catalog would give wh_loader DML and staff
-- SELECT: only the gatekeeper writes, the evidence worker reads.
REVOKE ALL ON catalog.ext_grant_scope FROM PUBLIC, wh_loader, wh_analyst;
GRANT USAGE ON SCHEMA catalog TO wh_gatekeeper;
GRANT SELECT, INSERT, UPDATE, DELETE ON catalog.ext_grant_scope TO wh_gatekeeper;
GRANT SELECT ON catalog.ext_grant_scope TO wh_loader;

-- Text array from a JSON array (NULL or [] -> empty).
CREATE FUNCTION catalog.jsonb_text_array(value jsonb) RETURNS text[]
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    SET search_path = pg_catalog
AS $fn$
    SELECT CASE WHEN jsonb_typeof(value) = 'array'
                THEN coalesce(ARRAY(SELECT jsonb_array_elements_text(value)), '{}')
                ELSE '{}'::text[] END
$fn$;

-- The packages a scope covers. Keys of scope (all optional; empty = all):
-- package_types, org_ids, state_fips, taxa (text arrays), year_from, year_to
-- (integers). Years need the package's temporal coverage to overlap.
CREATE FUNCTION catalog.ext_package_ids_for(scope jsonb) RETURNS uuid[]
    LANGUAGE sql STABLE
    SET search_path = pg_catalog
AS $fn$
    WITH s AS (
        SELECT catalog.jsonb_text_array(scope -> 'package_types') AS types,
               catalog.jsonb_text_array(scope -> 'org_ids') AS orgs,
               catalog.jsonb_text_array(scope -> 'state_fips') AS states,
               ARRAY(SELECT lower(t) FROM unnest(catalog.jsonb_text_array(scope -> 'taxa')) t) AS taxa,
               CASE WHEN jsonb_typeof(scope -> 'year_from') = 'number'
                    THEN (scope ->> 'year_from')::integer END AS year_from,
               CASE WHEN jsonb_typeof(scope -> 'year_to') = 'number'
                    THEN (scope ->> 'year_to')::integer END AS year_to
    )
    SELECT coalesce(array_agg(p.id ORDER BY p.id), '{}')
      FROM catalog.package p, s
     WHERE p.state = 'active' AND p.type = 'dataset'
       AND p.allow_aggregate_use
       AND NOT catalog.is_embargoed(p.embargo_until)
       AND EXISTS (SELECT 1 FROM lineage.load_run r
                    WHERE r.package_id = p.id AND r.status = 'succeeded')
       AND (cardinality(s.types) = 0 OR p.package_type = ANY (s.types))
       AND (cardinality(s.orgs) = 0 OR p.owner_org_id::text = ANY (s.orgs))
       AND (cardinality(s.states) = 0 OR p.state_fips && s.states)
       AND (cardinality(s.taxa) = 0 OR EXISTS (
                SELECT 1 FROM unnest(p.taxa) t WHERE lower(t) = ANY (s.taxa)))
       AND (s.year_from IS NULL OR coalesce(p.temporal_end, p.temporal_start)
                >= make_date(s.year_from, 1, 1))
       AND (s.year_to IS NULL OR coalesce(p.temporal_start, p.temporal_end)
                <= make_date(s.year_to, 12, 31))
$fn$;
COMMENT ON FUNCTION catalog.ext_package_ids_for(jsonb) IS
    'Contributed, not embargoed, loaded datasets matching a grant scope (architecture.md 6.7).';

-- The packages of the session's login (session_user: a SET ROLE cannot
-- borrow another login's scope). Empty for any role without a scope row,
-- REWI staff included (their analyst_read policy shows them everything).
CREATE FUNCTION catalog.ext_package_ids() RETURNS uuid[]
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path = pg_catalog
AS $fn$
    SELECT coalesce((
        SELECT catalog.ext_package_ids_for(g.scope)
          FROM catalog.ext_grant_scope g
         WHERE g.role_name = session_user::text
           AND (g.expires_at IS NULL OR g.expires_at > now())), '{}')
$fn$;
COMMENT ON FUNCTION catalog.ext_package_ids() IS
    'Packages the current outside-analyst login may read; used by the analyst_ext_read policies.';

REVOKE ALL ON FUNCTION catalog.jsonb_text_array(jsonb), catalog.ext_package_ids_for(jsonb),
    catalog.ext_package_ids() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.ext_package_ids() TO wh_analyst_ext;
-- The extract builder (ckan-worker-evidence) applies the same set.
GRANT EXECUTE ON FUNCTION catalog.jsonb_text_array(jsonb), catalog.ext_package_ids_for(jsonb)
    TO wh_loader;

-- ---------------------------------------------------------------------------
-- Row security: a third policy on every fact table
-- ---------------------------------------------------------------------------
-- Three policies per table now: loader_all, analyst_read (staff and the
-- owner, USING true) and analyst_ext_read (outside analysts, their grant's
-- packages). The InitPlan form (SELECT ...) evaluates the package set once
-- per query, not per row.
CREATE OR REPLACE FUNCTION core.protect_fact_table(tbl regclass) RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    ext_using text := 'package_id = ANY ((SELECT catalog.ext_package_ids())::uuid[])';
BEGIN
    IF tbl = 'core.facility'::regclass THEN
        -- Reference facilities (USGS seeding) belong to no package.
        ext_using := 'package_id IS NULL OR ' || ext_using;
    END IF;
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('DROP POLICY IF EXISTS loader_all ON %s', tbl);
    EXECUTE format('DROP POLICY IF EXISTS analyst_read ON %s', tbl);
    EXECUTE format('DROP POLICY IF EXISTS analyst_ext_read ON %s', tbl);
    EXECUTE format('CREATE POLICY loader_all ON %s TO wh_loader USING (true) WITH CHECK (true)', tbl);
    EXECUTE format('CREATE POLICY analyst_read ON %s FOR SELECT TO wh_analyst, wh_owner USING (true)', tbl);
    EXECUTE format('CREATE POLICY analyst_ext_read ON %s FOR SELECT TO wh_analyst_ext USING (%s)',
                   tbl, ext_using);
    EXECUTE format('GRANT SELECT ON %s TO wh_analyst_ext', tbl);
END
$fn$;
REVOKE ALL ON FUNCTION core.protect_fact_table(regclass) FROM PUBLIC;

-- Every table that has analyst_read, partitions included, gets the new set.
DO $do$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT DISTINCT format('%I.%I', schemaname, tablename)
               FROM pg_policies WHERE policyname = 'analyst_read'
    LOOP
        PERFORM core.protect_fact_table(t::regclass);
    END LOOP;
END
$do$;

-- New GPS partitions: protect_fact_table gives them all three policies and
-- the analyst_ext grant.
CREATE OR REPLACE FUNCTION core.ensure_gps_partition(year integer) RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
DECLARE
    part text := format('gps_fix_%s', year);
    qualified text := format('movement.%I', part);
BEGIN
    IF year < 1900 OR year > 2200 THEN
        RAISE EXCEPTION 'GPS fix year % is out of range', year;
    END IF;
    IF to_regclass(qualified) IS NULL THEN
        EXECUTE format(
            'CREATE TABLE %s PARTITION OF movement.gps_fix FOR VALUES FROM (%L) TO (%L)',
            qualified, make_timestamptz(year, 1, 1, 0, 0, 0, 'UTC'),
            make_timestamptz(year + 1, 1, 1, 0, 0, 0, 'UTC'));
        PERFORM core.protect_fact_table(qualified::regclass);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %s TO wh_loader', qualified);
        EXECUTE format('GRANT SELECT ON %s TO wh_analyst', qualified);
    END IF;
    RETURN qualified;
END
$fn$;
REVOKE ALL ON FUNCTION core.ensure_gps_partition(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core.ensure_gps_partition(integer) TO wh_loader;

-- ---------------------------------------------------------------------------
-- catalog.package: row security, because the effort views read it with the
-- caller's rights. Not FORCEd: the owner (marts, dossier, catalog views)
-- reads every row as before.
-- ---------------------------------------------------------------------------
ALTER TABLE catalog.package ENABLE ROW LEVEL SECURITY;
CREATE POLICY loader_all ON catalog.package TO wh_loader USING (true) WITH CHECK (true);
CREATE POLICY analyst_read ON catalog.package FOR SELECT TO wh_analyst USING (true);
CREATE POLICY analyst_ext_read ON catalog.package FOR SELECT TO wh_analyst_ext
    USING (id = ANY ((SELECT catalog.ext_package_ids())::uuid[]));
-- Only what the effort views join on.
GRANT SELECT (id, research_project_id) ON catalog.package TO wh_analyst_ext;

-- ---------------------------------------------------------------------------
-- Catalog views for outside analysts (owner's rights, filtered by the
-- login's grant). Private datasets and hidden organizations keep a stable id
-- and show "Withheld" instead of their name and title (decision 2).
-- ---------------------------------------------------------------------------
CREATE VIEW catalog.v_ext_package WITH (security_barrier = true) AS
SELECT p.id AS package_id,
       w.withheld,
       CASE WHEN w.withheld THEN NULL ELSE p.name END AS name,
       CASE WHEN w.withheld THEN 'Withheld' ELSE p.title END AS title,
       p.package_type,
       p.access_tier,
       p.owner_org_id,
       CASE WHEN coalesce(o.hidden, false) THEN 'Withheld' ELSE coalesce(o.title, o.name) END
           AS organization,
       p.research_project_id,
       p.state_fips,
       p.taxa,
       p.technology,
       p.temporal_start,
       p.temporal_end,
       p.warehouse_load_id AS load_id
  FROM catalog.package p
  LEFT JOIN catalog.organization o ON o.id = p.owner_org_id
  CROSS JOIN LATERAL (SELECT (p.access_tier = 'private' OR p.private
                              OR coalesce(o.hidden, false)) AS withheld) w
 WHERE p.id = ANY ((SELECT catalog.ext_package_ids())::uuid[]);
COMMENT ON VIEW catalog.v_ext_package IS
    'Datasets of the current outside-analyst grant; Private ones and those of hidden organizations withheld.';

CREATE VIEW catalog.v_ext_organization WITH (security_barrier = true) AS
SELECT o.id AS org_id,
       coalesce(o.hidden, false) AS withheld,
       CASE WHEN coalesce(o.hidden, false) THEN NULL ELSE o.name END AS name,
       CASE WHEN coalesce(o.hidden, false) THEN 'Withheld' ELSE coalesce(o.title, o.name) END
           AS title
  FROM catalog.organization o
 WHERE o.id IN (SELECT p.owner_org_id FROM catalog.package p
                 WHERE p.id = ANY ((SELECT catalog.ext_package_ids())::uuid[]));
COMMENT ON VIEW catalog.v_ext_organization IS
    'Organizations owning data in the current outside-analyst grant; hidden ones withheld.';

-- What to cite (decision 6): the dataset (or "Withheld"), the version of its
-- package type, the mapping version and the date of the current load. The
-- only view of lineage outside analysts get.
CREATE VIEW catalog.v_ext_citation WITH (security_barrier = true) AS
SELECT v.package_id,
       v.title,
       v.name,
       v.organization,
       r.package_type,
       r.type_version,
       r.mapping_version,
       r.load_id,
       r.finished_at AS loaded_at
  FROM catalog.v_ext_package v
  JOIN lineage.load_run r ON r.package_id = v.package_id AND r.status = 'succeeded';
COMMENT ON VIEW catalog.v_ext_citation IS
    'Dataset, package type and mapping versions and load date of each dataset of the current outside-analyst grant.';

-- Papers are Public records (their tier is fixed to public).
CREATE VIEW catalog.v_ext_paper AS
SELECT id AS paper_id, name, title, doi, year, journal, citation, open_access
  FROM catalog.paper
 WHERE state = 'active';
COMMENT ON VIEW catalog.v_ext_paper IS 'Papers (Public records) for outside analysts.';

-- Paper links to datasets, only for the grant's datasets.
CREATE VIEW literature.v_ext_paper_dataset WITH (security_barrier = true) AS
SELECT d.paper_id, d.package_id
  FROM literature.paper_dataset d
 WHERE d.package_id = ANY ((SELECT catalog.ext_package_ids())::uuid[]);

-- Facility aliases from packages (EIA codes are rewi:sensitive) only for the
-- grant's packages; seeded aliases for everyone.
CREATE VIEW core.v_ext_facility_alias WITH (security_barrier = true) AS
SELECT a.facility_id, a.alias, a.source_package_id
  FROM core.facility_alias a
 WHERE a.source_package_id IS NULL
    OR a.source_package_id = ANY ((SELECT catalog.ext_package_ids())::uuid[]);

-- ---------------------------------------------------------------------------
-- Grants (architecture.md 1.4)
-- ---------------------------------------------------------------------------
GRANT USAGE ON SCHEMA catalog, core, camtrap, movement, facility, operations, effort,
    literature, renewable_wildlife_obs, mart TO wh_analyst_ext;
GRANT SELECT ON catalog.v_ext_package, catalog.v_ext_organization, catalog.v_ext_citation,
    catalog.v_ext_paper TO wh_analyst_ext;
GRANT SELECT ON core.us_state, core.us_county, core.bcr, core.ecoregion_l3, core.taxon,
    core.taxon_match, core.v_facility_public, core.v_ext_facility_alias TO wh_analyst_ext;
GRANT SELECT ON literature.paper_project, literature.paper_facility, literature.paper_taxon,
    literature.v_ext_paper_dataset TO wh_analyst_ext;
GRANT SELECT ON ALL TABLES IN SCHEMA effort TO wh_analyst_ext;
-- The views are read-only for everyone (the schema default privileges grant
-- wh_loader DML on new relations).
REVOKE INSERT, UPDATE, DELETE ON catalog.v_ext_package, catalog.v_ext_organization,
    catalog.v_ext_citation, catalog.v_ext_paper, literature.v_ext_paper_dataset,
    core.v_ext_facility_alias FROM wh_loader;
