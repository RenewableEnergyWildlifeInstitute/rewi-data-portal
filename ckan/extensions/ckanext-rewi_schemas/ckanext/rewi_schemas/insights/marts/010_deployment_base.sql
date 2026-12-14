-- 010_deployment_base.sql: one row per camera-trap deployment with its
-- dataset's tier and its place (internal; architecture.md 10.2).
--
-- rewi-mart: mart.deployment_base
--
-- Every row-derived measure of the other marts (camera-days, deployments,
-- species, the training set) starts here, so they all agree on three
-- things:
--   * the contribution rule (architecture.md 6.7, client decisions
--     2026-12-14): aggregate_ok is true for a dataset in
--     catalog.v_warehouse_package, i.e. contributed, not under embargo and
--     with a current load. Any tier may contribute (Public data and
--     facility registers always do); a dataset that is not contributed, or
--     is embargoed, never counts, even before its rows are withdrawn.
--     is_public adds access_tier = 'public' for the measures anonymous
--     visitors see;
--   * the place: the deployment point's state, BCR and EPA L3 ecoregion,
--     else the facility's, else the dataset's only state;
--   * the effort: effort.v_camtrap_effort (deployment days).
--
-- Only active datasets mirrored in catalog.package contribute. This view
-- holds per-deployment rows of every tier, so it is internal: only the
-- owner (which refreshes it) and analysts read it; wh_mart and wh_app are
-- revoked below.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

-- CASCADE: every mart below depends on this view; the files that follow
-- recreate them.
DROP MATERIALIZED VIEW IF EXISTS mart.deployment_base CASCADE;

CREATE MATERIALIZED VIEW mart.deployment_base AS
SELECT d.deployment_pk,
       d.package_id,
       p.owner_org_id,
       p.study_id,
       p.research_project_id,
       p.access_tier,
       (p.access_tier = 'public' AND w.package_id IS NOT NULL) AS is_public,
       (w.package_id IS NOT NULL) AS aggregate_ok,
       coalesce(p.package_type, 'unknown') AS package_type,
       coalesce(p.technology, 'unknown') AS package_technology,
       d.facility_id,
       f.technology AS facility_technology,
       coalesce(st.state_fips, f.state_fips::text,
                CASE WHEN cardinality(p.state_fips) = 1 THEN p.state_fips[1] END) AS state_fips,
       coalesce(bc.bcr, f.bcr) AS bcr,
       coalesce(eco.eco_l3, f.eco_l3) AS eco_l3,
       d.deployment_start,
       d.deployment_end,
       extract(year FROM d.deployment_start AT TIME ZONE 'UTC')::integer AS deploy_year,
       e.effort_days AS camera_days,
       d.camera_height,
       ST_X(pt.geom) AS lon,
       ST_Y(pt.geom) AS lat
  FROM camtrap.deployment d
  JOIN catalog.package p
    ON p.id = d.package_id AND p.state = 'active' AND p.type = 'dataset'
  LEFT JOIN catalog.v_warehouse_package w ON w.package_id = d.package_id
  LEFT JOIN core.facility f ON f.facility_id = d.facility_id
  LEFT JOIN effort.v_camtrap_effort e ON e.deployment_pk = d.deployment_pk
 CROSS JOIN LATERAL (
       SELECT coalesce(d.geom,
                       CASE WHEN d.longitude IS NOT NULL AND d.latitude IS NOT NULL
                            THEN ST_SetSRID(ST_MakePoint(d.longitude, d.latitude), 4326) END) AS geom
       ) pt
  LEFT JOIN LATERAL (
       SELECT s.state_fips::text AS state_fips FROM core.us_state s
        WHERE pt.geom IS NOT NULL AND ST_Intersects(s.geom, pt.geom)
        ORDER BY s.state_fips LIMIT 1) st ON true
  LEFT JOIN LATERAL (
       SELECT b.bcr FROM core.bcr b
        WHERE pt.geom IS NOT NULL AND ST_Intersects(b.geom, pt.geom)
        ORDER BY b.bcr LIMIT 1) bc ON true
  LEFT JOIN LATERAL (
       SELECT x.eco_l3 FROM core.ecoregion_l3 x
        WHERE pt.geom IS NOT NULL AND ST_Intersects(x.geom, pt.geom)
        ORDER BY x.eco_l3 LIMIT 1) eco ON true;

CREATE UNIQUE INDEX deployment_base_pk ON mart.deployment_base (deployment_pk);
CREATE INDEX deployment_base_package_idx ON mart.deployment_base (package_id);

COMMENT ON MATERIALIZED VIEW mart.deployment_base IS
    'Internal: camera-trap deployments with tier, place and effort (component insights). Not for the web or apps.';

REVOKE ALL ON mart.deployment_base FROM wh_mart, wh_app;
