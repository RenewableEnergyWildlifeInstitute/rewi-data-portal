-- 040_project_effort.sql: effort per research project (architecture.md 10.2,
-- "Project page").
--
-- rewi-mart: mart.project_effort
--
-- Contribution rule: only datasets contributed to the Evidence Warehouse,
-- not under embargo and with a current load (aggregate_ok, architecture.md
-- 6.7). The measures come in two sets because the project page is
-- anonymous while contribution (rewi_allow_aggregate_use) covers logged-in
-- insights: public_* columns count Public datasets only and are what an
-- anonymous visitor gets; the unprefixed columns add contributed
-- Restricted Access and Private datasets and are served to logged-in users
-- (actions.rewi_stats_project_effort).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.project_effort CASCADE;

CREATE MATERIALIZED VIEW mart.project_effort AS
WITH pkg AS (
    SELECT *
      FROM mart.package_effort
     WHERE aggregate_ok AND research_project_id IS NOT NULL
), totals AS (
    SELECT research_project_id AS project_id,
           count(*)::integer AS n_datasets,
           count(DISTINCT owner_org_id)::integer AS n_owners,
           sum(n_deployments)::integer AS n_deployments,
           round(sum(effort_days), 1) AS camera_days,
           sum(n_detections)::bigint AS n_detections,
           sum(n_gps_fixes)::bigint AS n_gps_fixes,
           sum(n_tag_deployments)::integer AS n_tag_deployments,
           sum(n_surveys)::integer AS n_surveys,
           round(sum(survey_person_hours), 1) AS survey_person_hours,
           min(first_ts) AS first_ts,
           max(last_ts) AS last_ts,
           count(*) FILTER (WHERE is_public)::integer AS public_n_datasets,
           coalesce(sum(n_deployments) FILTER (WHERE is_public), 0)::integer AS public_n_deployments,
           round(coalesce(sum(effort_days) FILTER (WHERE is_public), 0), 1) AS public_camera_days,
           coalesce(sum(n_detections) FILTER (WHERE is_public), 0)::bigint AS public_n_detections,
           coalesce(sum(n_gps_fixes) FILTER (WHERE is_public), 0)::bigint AS public_n_gps_fixes,
           coalesce(sum(n_surveys) FILTER (WHERE is_public), 0)::integer AS public_n_surveys,
           round(coalesce(sum(survey_person_hours) FILTER (WHERE is_public), 0), 1) AS public_survey_person_hours,
           min(first_ts) FILTER (WHERE is_public) AS public_first_ts,
           max(last_ts) FILTER (WHERE is_public) AS public_last_ts
      FROM pkg
     GROUP BY research_project_id
), species AS (
    SELECT db.research_project_id AS project_id,
           count(DISTINCT x.scientific_name)::integer AS n_species,
           count(DISTINCT x.scientific_name) FILTER (WHERE db.is_public)::integer AS public_n_species
      FROM mart.detection_base x
      JOIN mart.deployment_base db ON db.deployment_pk = x.deployment_pk
     WHERE db.aggregate_ok AND db.research_project_id IS NOT NULL
     GROUP BY db.research_project_id
), states AS (
    SELECT research_project_id AS project_id,
           array_agg(DISTINCT state_fips ORDER BY state_fips) AS state_fips,
           coalesce(array_agg(DISTINCT state_fips ORDER BY state_fips)
                    FILTER (WHERE is_public), '{}') AS public_state_fips
      FROM mart.deployment_base
     WHERE aggregate_ok AND research_project_id IS NOT NULL AND state_fips IS NOT NULL
     GROUP BY research_project_id
)
SELECT t.project_id,
       t.n_datasets, t.n_owners, t.n_deployments, t.camera_days, t.n_detections,
       coalesce(s.n_species, 0) AS n_species,
       t.n_gps_fixes, t.n_tag_deployments, t.n_surveys, t.survey_person_hours,
       t.first_ts, t.last_ts,
       coalesce(st.state_fips, '{}') AS state_fips,
       t.public_n_datasets, t.public_n_deployments, t.public_camera_days,
       t.public_n_detections, coalesce(s.public_n_species, 0) AS public_n_species,
       t.public_n_gps_fixes, t.public_n_surveys, t.public_survey_person_hours,
       t.public_first_ts, t.public_last_ts,
       coalesce(st.public_state_fips, '{}') AS public_state_fips
  FROM totals t
  LEFT JOIN species s ON s.project_id = t.project_id
  LEFT JOIN states st ON st.project_id = t.project_id;

CREATE UNIQUE INDEX project_effort_pk ON mart.project_effort (project_id);

COMMENT ON MATERIALIZED VIEW mart.project_effort IS
    'Effort per research project: public_* from Public datasets, the rest adds contributed datasets of other tiers (component insights).';

REVOKE ALL ON mart.project_effort FROM wh_app;
GRANT SELECT ON mart.project_effort TO wh_mart;
