-- 050_coverage_state.sql: the public US coverage map by state (R15;
-- architecture.md 10.2).
--
-- rewi-mart: mart.coverage_state
--
-- Tier rules (the 10.2 table):
--   * metadata counts (datasets, projects, organizations) come from PUBLIC
--     and META-ONLY datasets in catalog.package, whose states were derived
--     from the generalised geometry; PRIVATE datasets never count;
--   * measures (deployments, camera-days, species) come from PUBLIC rows
--     only;
--   * facilities are those of the public facility registry (USWTDB/USPVDB
--     seeds, manual entries) and of PUBLIC or META-ONLY facility packages,
--     placed by their state.
--
-- Filters. One row per state x package_type x technology x year, with
-- 'all' (and year 0) rows precomputed, so a filtered map is a plain lookup
-- and distinct counts are never added up. A dataset counts in every year
-- its temporal range covers; deployments count in the year they started.
-- Facilities have no package type or year: n_facilities is filled on the
-- package_type 'all', year 0 rows only (NULL elsewhere).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.coverage_state CASCADE;

CREATE MATERIALIZED VIEW mart.coverage_state AS
WITH pkg AS (
    SELECT p.id, p.research_project_id, p.owner_org_id,
           coalesce(p.package_type, 'unknown') AS package_type,
           coalesce(p.technology, 'unknown') AS technology,
           sf.state_fips, p.temporal_start, p.temporal_end
      FROM catalog.package p
     CROSS JOIN LATERAL unnest(p.state_fips) AS sf(state_fips)
     WHERE p.state = 'active' AND p.type = 'dataset'
       AND p.access_tier IN ('public', 'meta_only')
), pkg_year AS (
    SELECT pkg.*, 0 AS year FROM pkg
    UNION ALL
    SELECT pkg.*, y.year
      FROM pkg
     CROSS JOIN LATERAL (
           SELECT greatest(extract(year FROM pkg.temporal_start)::integer, 1900) AS y0,
                  extract(year FROM coalesce(pkg.temporal_end, pkg.temporal_start))::integer AS y1
           ) r
     CROSS JOIN LATERAL generate_series(
           r.y0, least(r.y1, extract(year FROM now())::integer + 1, r.y0 + 99)) AS y(year)
     WHERE pkg.temporal_start IS NOT NULL
), meta AS (
    SELECT state_fips,
           CASE WHEN grouping(package_type) = 1 THEN 'all' ELSE package_type END AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           year,
           count(DISTINCT id)::integer AS n_datasets,
           count(DISTINCT research_project_id)::integer AS n_projects,
           count(DISTINCT owner_org_id)::integer AS n_organizations
      FROM pkg_year
     GROUP BY state_fips, year, CUBE (package_type, technology)
), dep AS (
    SELECT deployment_pk, state_fips, package_type,
           package_technology AS technology, camera_days, deploy_year
      FROM mart.deployment_base
     WHERE is_public AND state_fips IS NOT NULL
), dep_year AS (
    SELECT dep.*, 0 AS year FROM dep
    UNION ALL
    SELECT dep.*, dep.deploy_year FROM dep WHERE dep.deploy_year IS NOT NULL
), effort AS (
    SELECT state_fips,
           CASE WHEN grouping(package_type) = 1 THEN 'all' ELSE package_type END AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           year,
           count(*)::integer AS n_deployments,
           round(coalesce(sum(camera_days), 0), 1) AS camera_days
      FROM dep_year
     GROUP BY state_fips, year, CUBE (package_type, technology)
), species AS (
    SELECT d.state_fips,
           CASE WHEN grouping(d.package_type) = 1 THEN 'all' ELSE d.package_type END AS package_type,
           CASE WHEN grouping(d.technology) = 1 THEN 'all' ELSE d.technology END AS technology,
           d.year,
           count(DISTINCT x.scientific_name)::integer AS n_species
      FROM dep_year d
      JOIN mart.detection_base x ON x.deployment_pk = d.deployment_pk
     GROUP BY d.state_fips, d.year, CUBE (d.package_type, d.technology)
), fac AS (
    SELECT state_fips,
           'all'::text AS package_type,
           CASE WHEN grouping(technology) = 1 THEN 'all' ELSE technology END AS technology,
           0 AS year,
           count(*)::integer AS n_facilities
      FROM (SELECT f.state_fips::text AS state_fips,
                   coalesce(f.technology, 'unknown') AS technology
              FROM core.facility f
              LEFT JOIN catalog.package fp ON fp.id = f.package_id
             WHERE f.state_fips IS NOT NULL
               AND (f.package_id IS NULL
                    OR (fp.state = 'active' AND fp.access_tier IN ('public', 'meta_only')))
           ) f
     GROUP BY state_fips, ROLLUP (technology)
), keys AS (
    SELECT state_fips, package_type, technology, year FROM meta
    UNION SELECT state_fips, package_type, technology, year FROM effort
    UNION SELECT state_fips, package_type, technology, year FROM fac
)
SELECT k.state_fips,
       s.stusps::text AS stusps,
       s.name AS state,
       k.package_type,
       k.technology,
       k.year,
       coalesce(m.n_datasets, 0) AS n_datasets,
       coalesce(m.n_projects, 0) AS n_projects,
       coalesce(m.n_organizations, 0) AS n_organizations,
       CASE WHEN k.package_type = 'all' AND k.year = 0
            THEN coalesce(f.n_facilities, 0) END AS n_facilities,
       coalesce(e.n_deployments, 0) AS n_deployments,
       coalesce(e.camera_days, 0) AS camera_days,
       coalesce(sp.n_species, 0) AS n_species
  FROM keys k
  LEFT JOIN meta m USING (state_fips, package_type, technology, year)
  LEFT JOIN effort e USING (state_fips, package_type, technology, year)
  LEFT JOIN species sp USING (state_fips, package_type, technology, year)
  LEFT JOIN fac f USING (state_fips, package_type, technology, year)
  JOIN core.us_state s ON s.state_fips::text = k.state_fips;

CREATE UNIQUE INDEX coverage_state_pk
    ON mart.coverage_state (state_fips, package_type, technology, year);

COMMENT ON MATERIALIZED VIEW mart.coverage_state IS
    'Public coverage by state: metadata counts from PUBLIC+META-ONLY, measures from PUBLIC only (component insights, R15).';

GRANT SELECT ON mart.coverage_state TO wh_mart, wh_app, wh_analyst_ext;
