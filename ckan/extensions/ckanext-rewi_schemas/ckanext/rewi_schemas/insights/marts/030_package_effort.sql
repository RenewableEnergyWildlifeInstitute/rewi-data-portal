-- 030_package_effort.sql: survey effort and row-derived measures per dataset
-- (architecture.md 10.2).
--
-- rewi-mart: mart.package_effort
--
-- One row per active dataset of the catalog, every tier, with its tier
-- flags so readers apply the rule they need (is_public / aggregate_ok, as
-- in mart.deployment_base: only contributed, not embargoed datasets with a
-- current load have either). effort_days is camera-trap deployment days
-- (effort.v_camtrap_effort), the column architecture.md 10.2's
-- state-summary SQL sums. Survey effort is solar observational surveys
-- (effort.v_plot_effort, aborted surveys excluded): n_surveys and their
-- person-hours (search minutes x observers / 60).
--
-- Readable by wh_mart (CKAN web) only: it holds per-dataset measures of
-- Restricted Access and Private datasets, which the apps must never see.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.package_effort CASCADE;

CREATE MATERIALIZED VIEW mart.package_effort AS
WITH dep AS (
    SELECT package_id,
           count(*) AS n_deployments,
           coalesce(sum(camera_days), 0) AS effort_days,
           min(deployment_start) AS first_ts,
           max(coalesce(deployment_end, deployment_start)) AS last_ts
      FROM mart.deployment_base
     GROUP BY package_id
), det AS (
    SELECT db.package_id,
           sum(x.detections) AS n_detections,
           count(DISTINCT x.scientific_name) AS n_species
      FROM mart.detection_base x
      JOIN mart.deployment_base db ON db.deployment_pk = x.deployment_pk
     GROUP BY db.package_id
), gps AS (
    SELECT package_id, count(*) AS n_gps_fixes
      FROM movement.gps_fix
     GROUP BY package_id
), tag AS (
    SELECT package_id,
           count(*) AS n_tag_deployments,
           count(DISTINCT animal_pk) AS n_animals
      FROM movement.tag_deployment
     GROUP BY package_id
), survey AS (
    SELECT package_id,
           count(*) AS n_surveys,
           sum(person_minutes) / 60.0 AS survey_person_hours,
           min(start_ts) AS first_ts,
           max(end_ts) AS last_ts
      FROM effort.v_plot_effort
     GROUP BY package_id
)
SELECT p.id AS package_id,
       p.owner_org_id,
       p.study_id,
       p.research_project_id,
       p.access_tier,
       (p.access_tier = 'public' AND w.package_id IS NOT NULL) AS is_public,
       (w.package_id IS NOT NULL) AS aggregate_ok,
       coalesce(p.package_type, 'unknown') AS package_type,
       coalesce(p.technology, 'unknown') AS technology,
       coalesce(dep.n_deployments, 0)::integer AS n_deployments,
       round(coalesce(dep.effort_days, 0), 2) AS effort_days,
       coalesce(det.n_detections, 0)::bigint AS n_detections,
       coalesce(det.n_species, 0)::integer AS n_species,
       coalesce(gps.n_gps_fixes, 0)::bigint AS n_gps_fixes,
       coalesce(tag.n_tag_deployments, 0)::integer AS n_tag_deployments,
       coalesce(tag.n_animals, 0)::integer AS n_animals,
       coalesce(survey.n_surveys, 0)::integer AS n_surveys,
       round(coalesce(survey.survey_person_hours, 0), 2) AS survey_person_hours,
       nullif(least(coalesce(dep.first_ts, 'infinity'),
                    coalesce(survey.first_ts, 'infinity')), 'infinity') AS first_ts,
       nullif(greatest(coalesce(dep.last_ts, '-infinity'),
                       coalesce(survey.last_ts, '-infinity')), '-infinity') AS last_ts
  FROM catalog.package p
  LEFT JOIN catalog.v_warehouse_package w ON w.package_id = p.id
  LEFT JOIN dep ON dep.package_id = p.id
  LEFT JOIN det ON det.package_id = p.id
  LEFT JOIN gps ON gps.package_id = p.id
  LEFT JOIN tag ON tag.package_id = p.id
  LEFT JOIN survey ON survey.package_id = p.id
 WHERE p.state = 'active' AND p.type = 'dataset';

CREATE UNIQUE INDEX package_effort_pk ON mart.package_effort (package_id);
CREATE INDEX package_effort_project_idx ON mart.package_effort (research_project_id);

COMMENT ON MATERIALIZED VIEW mart.package_effort IS
    'Effort and row counts per dataset, all tiers, with tier flags (component insights; CKAN web only).';

REVOKE ALL ON mart.package_effort FROM wh_app;
GRANT SELECT ON mart.package_effort TO wh_mart;
