-- 100_sim_training_set.sql: training data of the R25 solar camera-trap
-- simulation (architecture.md 10.2 and 10.6).
--
-- rewi-mart: mart.sim_training_set
--
-- The contract with component simapp (apps/jobs/fit_sim_model.R,
-- rewicov::sim_prepare_training):
--   * one row per deployment x detected species; a deployment with no
--     detections appears once with scientific_name NULL and detections 0,
--     so it still counts as zero-detection effort;
--   * camera_days > 0 on every row (deployments without usable dates are
--     left out);
--   * technology is the matched facility's (NULL when the deployment has no
--     facility: a control site for the model);
--   * lon / lat are the deployment point.
-- Contribution rule: contributed data that are not under embargo and have
-- a current load (aggregate_ok, catalog.v_warehouse_package), for the
-- deployments and equally for the facility characteristics and operations
-- joined to them (those come from their own packages, with their own
-- settings). The species release rule (5/3) is applied by the model job
-- (sim.model_species.released), not here: the model needs every row.
--
-- The facility characteristics are the version valid when the deployment
-- started, else the latest; vegetation management is the latest mowing,
-- grazing or herbicide event before the deployment ended, else
-- 'pollinator' for pollinator habitat, else unknown (NULL, the model's
-- baseline).
--
-- Readable by wh_trainer only (and analysts): it holds deployment points
-- of contributed Restricted Access and Private data. The default
-- privileges of the mart schema grant every new view to wh_mart and wh_app,
-- so they are revoked explicitly.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.sim_training_set CASCADE;

CREATE MATERIALIZED VIEW mart.sim_training_set AS
WITH dep AS (
    SELECT * FROM mart.deployment_base WHERE aggregate_ok AND camera_days > 0
), usable AS (
    SELECT w.package_id AS id FROM catalog.v_warehouse_package w
), ch AS (
    SELECT DISTINCT ON (dep.deployment_pk)
           dep.deployment_pk, c.panel_mount, c.panel_height_min_m, c.row_spacing_m,
           c.fence_type, c.wildlife_permeable_fence, c.vegetation_cover, c.lighting,
           c.total_area_ha
      FROM dep
      JOIN facility.characteristics c ON c.facility_id = dep.facility_id
      JOIN usable u ON u.id = c.package_id
     ORDER BY dep.deployment_pk,
              (c.valid_from <= coalesce(dep.deployment_start::date, current_date)
               AND (c.valid_to IS NULL
                    OR c.valid_to > coalesce(dep.deployment_start::date, current_date))) DESC,
              c.valid_from DESC
), ops AS (
    SELECT DISTINCT ON (dep.deployment_pk) dep.deployment_pk, s.activity_type
      FROM dep
      JOIN operations.schedule s ON s.facility_id = dep.facility_id
      JOIN usable u ON u.id = s.package_id
     WHERE s.activity_type IN ('mowing', 'grazing', 'herbicide')
       AND s.start_ts <= coalesce(dep.deployment_end, now())
     ORDER BY dep.deployment_pk, s.start_ts DESC
)
SELECT dep.deployment_pk,
       dep.package_id,
       dep.study_id,
       dep.owner_org_id,
       dep.facility_id,
       dep.facility_technology AS technology,
       dep.state_fips,
       dep.bcr,
       dep.eco_l3,
       x.scientific_name,
       x.taxon_id,
       coalesce(x.detections, 0)::integer AS detections,
       dep.camera_days::numeric AS camera_days,
       dep.camera_height,
       ch.panel_mount,
       ch.panel_height_min_m,
       ch.row_spacing_m,
       ch.fence_type,
       ch.wildlife_permeable_fence,
       ch.vegetation_cover,
       CASE ops.activity_type
            WHEN 'mowing' THEN 'mow'
            WHEN 'grazing' THEN 'graze'
            WHEN 'herbicide' THEN 'herbicide'
            ELSE CASE WHEN ch.vegetation_cover = 'pollinator_habitat' THEN 'pollinator' END
       END AS vegetation_mgmt,
       ch.lighting,
       f.capacity_mw,
       ch.total_area_ha,
       dep.lon,
       dep.lat
  FROM dep
  LEFT JOIN mart.detection_base x ON x.deployment_pk = dep.deployment_pk
  LEFT JOIN ch ON ch.deployment_pk = dep.deployment_pk
  LEFT JOIN ops ON ops.deployment_pk = dep.deployment_pk
  LEFT JOIN core.facility f ON f.facility_id = dep.facility_id;

-- NULLS NOT DISTINCT (PostgreSQL 15+): the one zero-detection row of a
-- deployment is still unique, which REFRESH ... CONCURRENTLY relies on.
CREATE UNIQUE INDEX sim_training_set_pk
    ON mart.sim_training_set (deployment_pk, scientific_name) NULLS NOT DISTINCT;

COMMENT ON MATERIALIZED VIEW mart.sim_training_set IS
    'R25 model training rows, PUBLIC + aggregate-use, one per deployment x species (component insights; wh_trainer only).';

REVOKE ALL ON mart.sim_training_set FROM PUBLIC, wh_mart, wh_app;
GRANT SELECT ON mart.sim_training_set TO wh_trainer;
