-- 090_species_by_region_registered.sql: which species were detected where,
-- for logged-in users, with the 5/3 rule (R25; architecture.md 10.2).
--
-- rewi-mart: mart.species_by_region_registered
--
-- Regions: the state and the Bird Conservation Region of each deployment
-- point (mart.deployment_base). Contribution rule: datasets contributed
-- to the Evidence Warehouse, not under embargo and with a current load
-- (aggregate_ok). A region x species row exists only when the detections come
-- from at least {{min_studies}} studies of at least {{min_owners}} owning
-- organizations.
--
-- region_camera_days (and the detection rate that uses it) is the effort of
-- all eligible deployments in the region, shown only when the region as a
-- whole meets the same rule. It does not depend on the species, so no
-- suppressed row can be recovered from it.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.species_by_region_registered CASCADE;

CREATE MATERIALIZED VIEW mart.species_by_region_registered AS
WITH dep AS (
    SELECT * FROM mart.deployment_base WHERE aggregate_ok
), regions AS (
    SELECT 'state'::text AS region_type, state_fips AS region_id,
           deployment_pk, study_id, owner_org_id, camera_days
      FROM dep WHERE state_fips IS NOT NULL
    UNION ALL
    SELECT 'bcr'::text, bcr::text,
           deployment_pk, study_id, owner_org_id, camera_days
      FROM dep WHERE bcr IS NOT NULL
), region_effort AS (
    SELECT region_type, region_id,
           count(DISTINCT study_id) AS n_studies,
           count(DISTINCT owner_org_id) AS n_owners,
           coalesce(sum(camera_days), 0) AS camera_days
      FROM regions
     GROUP BY region_type, region_id
), species AS (
    SELECT r.region_type, r.region_id, x.scientific_name,
           min(x.taxon_id) AS taxon_id,
           count(DISTINCT r.study_id)::integer AS n_studies,
           count(DISTINCT r.owner_org_id)::integer AS n_owners,
           count(DISTINCT r.deployment_pk)::integer AS n_deployments,
           sum(x.detections)::bigint AS detections
      FROM regions r
      JOIN mart.detection_base x ON x.deployment_pk = r.deployment_pk
     GROUP BY r.region_type, r.region_id, x.scientific_name
    HAVING count(DISTINCT r.study_id) >= {{min_studies}}      -- rewi.insights.min_studies
       AND count(DISTINCT r.owner_org_id) >= {{min_owners}}   -- rewi.insights.min_owners
)
SELECT sp.region_type,
       sp.region_id,
       coalesce(s.stusps::text, sp.region_id) AS region_code,
       coalesce(s.name, b.bcr_name, 'BCR ' || sp.region_id) AS region_name,
       sp.scientific_name,
       sp.taxon_id,
       t.vernacular_en,
       t.class AS taxon_class,
       sp.n_studies,
       sp.n_owners,
       sp.n_deployments,
       sp.detections,
       CASE WHEN re.n_studies >= {{min_studies}} AND re.n_owners >= {{min_owners}}
            THEN round(re.camera_days, 1) END AS region_camera_days,
       CASE WHEN re.n_studies >= {{min_studies}} AND re.n_owners >= {{min_owners}}
                 AND re.camera_days > 0
            THEN round(100.0 * sp.detections / re.camera_days, 3) END AS detections_per_100_days
  FROM species sp
  JOIN region_effort re USING (region_type, region_id)
  LEFT JOIN core.us_state s ON sp.region_type = 'state' AND s.state_fips::text = sp.region_id
  LEFT JOIN core.bcr b ON sp.region_type = 'bcr' AND b.bcr::text = sp.region_id
  LEFT JOIN core.taxon t ON t.taxon_id = sp.taxon_id;

CREATE UNIQUE INDEX species_by_region_registered_pk
    ON mart.species_by_region_registered (region_type, region_id, scientific_name);

COMMENT ON MATERIALIZED VIEW mart.species_by_region_registered IS
    'Logged-in species by state/BCR, contributed datasets, released at {{min_studies}} studies / {{min_owners}} owners (component insights, R25).';

GRANT SELECT ON mart.species_by_region_registered TO wh_mart, wh_app, wh_analyst_ext;
