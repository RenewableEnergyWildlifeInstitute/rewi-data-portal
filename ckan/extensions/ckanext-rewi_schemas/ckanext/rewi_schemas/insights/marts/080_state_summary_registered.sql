-- 080_state_summary_registered.sql: where are data, by state, for logged-in
-- users, with the 5/3 rule (R25; architecture.md 10.2).
--
-- rewi-mart: mart.state_summary_registered
--
-- Contribution rule: datasets contributed to the Evidence Warehouse, not
-- under embargo and with a current load (catalog.v_warehouse_package,
-- architecture.md 6.7), whatever their tier. A dataset that is not
-- contributed, embargoed or not loaded is not a study here. Study =
-- catalog.package.study_id (the research project, else the dataset; client
-- question 2 default).
--
-- Primary suppression: a state x package_type x technology cell is
-- released only with at least {{min_studies}} studies from at least
-- {{min_owners}} owning organizations (rewi.insights.min_studies /
-- min_owners, templated at --recreate).
--
-- Secondary suppression: the state rows (level 'state') and the national
-- row (level 'national', state_fips 'US') are computed from the released
-- cells only, so no total sits next to a suppressed cell that subtraction
-- could recover, and a state with no released cell has no row at all. The
-- page draws such states hatched, "Fewer than 5 studies from 3 owners".
--
-- Camera-days and deployments of a dataset are attributed to the state its
-- deployments are in (mart.deployment_base), not to every state it lists.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.state_summary_registered CASCADE;

CREATE MATERIALIZED VIEW mart.state_summary_registered AS
WITH elig AS (
    SELECT p.id AS package_id, p.study_id, p.owner_org_id, sf.state_fips,
           coalesce(p.package_type, 'unknown') AS package_type,
           coalesce(p.technology, 'unknown') AS technology
      FROM catalog.package p
      JOIN catalog.v_warehouse_package w ON w.package_id = p.id
     CROSS JOIN LATERAL unnest(p.state_fips) AS sf(state_fips)
      JOIN core.us_state s ON s.state_fips::text = sf.state_fips
     WHERE p.state = 'active' AND p.type = 'dataset'
), released AS (
    SELECT state_fips, package_type, technology
      FROM elig
     GROUP BY state_fips, package_type, technology
    HAVING count(DISTINCT study_id) >= {{min_studies}}      -- rewi.insights.min_studies
       AND count(DISTINCT owner_org_id) >= {{min_owners}}   -- rewi.insights.min_owners
), dep AS (
    SELECT package_id, state_fips,
           count(*) AS n_deployments,
           coalesce(sum(camera_days), 0) AS camera_days
      FROM mart.deployment_base
     WHERE aggregate_ok AND state_fips IS NOT NULL
     GROUP BY package_id, state_fips
), cells AS (
    SELECT e.*,
           coalesce(d.n_deployments, 0) AS n_deployments,
           coalesce(d.camera_days, 0) AS camera_days
      FROM elig e
      JOIN released r USING (state_fips, package_type, technology)
      LEFT JOIN dep d USING (package_id, state_fips)
), agg AS (
    SELECT CASE WHEN grouping(state_fips) = 1 THEN 'national'
                WHEN grouping(package_type) = 1 THEN 'state'
                ELSE 'detail' END AS level,
           CASE WHEN grouping(state_fips) = 1 THEN 'US' ELSE state_fips END AS state_fips,
           CASE WHEN grouping(package_type) = 1 THEN 'all' ELSE package_type END AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           count(DISTINCT study_id)::integer AS n_studies,
           count(DISTINCT owner_org_id)::integer AS n_owners,
           count(DISTINCT package_id)::integer AS n_datasets,
           coalesce(sum(n_deployments), 0)::integer AS n_deployments,
           round(coalesce(sum(camera_days), 0), 1) AS camera_days
      FROM cells
     GROUP BY GROUPING SETS ((state_fips, package_type, technology), (state_fips), ())
)
SELECT a.level,
       a.state_fips,
       s.stusps::text AS stusps,
       coalesce(s.name, 'United States') AS state,
       a.package_type,
       a.technology,
       a.n_studies,
       a.n_owners,
       a.n_datasets,
       a.n_deployments,
       a.camera_days
  FROM agg a
  LEFT JOIN core.us_state s ON s.state_fips::text = a.state_fips;

CREATE UNIQUE INDEX state_summary_registered_pk
    ON mart.state_summary_registered (state_fips, package_type, technology);

COMMENT ON MATERIALIZED VIEW mart.state_summary_registered IS
    'Logged-in state summary, contributed datasets with a current load, cells released at {{min_studies}} studies / {{min_owners}} owners; totals from released cells only (component insights, R25).';

GRANT SELECT ON mart.state_summary_registered TO wh_mart, wh_app, wh_analyst_ext;
