-- 020_detection_base.sql: detections per deployment and species (internal).
--
-- rewi-mart: mart.detection_base
--
-- A detection is one Camtrap DP observation of an animal. Camtrap DP allows
-- the same animals to be classified at event level and again per image
-- (observationLevel 'media'); counting both would double the numbers, so a
-- deployment that has event-level observations contributes those only, and
-- one without contributes whatever it has.
--
-- The species is the GBIF backbone name the loader matched (core.taxon),
-- else the verbatim name. Tier rules are applied by the marts that read
-- this view, through mart.deployment_base. Internal, like that view.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.detection_base CASCADE;

CREATE MATERIALIZED VIEW mart.detection_base AS
WITH level AS (
    SELECT o.deployment_pk,
           coalesce(bool_or(o.observation_level = 'event'), false) AS has_event
      FROM camtrap.observation o
     GROUP BY o.deployment_pk
), named AS (
    SELECT o.deployment_pk,
           coalesce(t.scientific_name, nullif(btrim(o.scientific_name), '')) AS scientific_name,
           o.taxon_id,
           o.count
      FROM camtrap.observation o
      JOIN mart.deployment_base db ON db.deployment_pk = o.deployment_pk
      JOIN level l ON l.deployment_pk = o.deployment_pk
      LEFT JOIN core.taxon t ON t.taxon_id = o.taxon_id
     WHERE o.observation_type = 'animal'
       AND (NOT l.has_event OR o.observation_level = 'event')
)
SELECT deployment_pk,
       scientific_name,
       min(taxon_id) AS taxon_id,
       count(*)::integer AS detections,
       sum(greatest(coalesce(count, 1), 1))::bigint AS individuals
  FROM named
 WHERE scientific_name IS NOT NULL
 GROUP BY deployment_pk, scientific_name;

CREATE UNIQUE INDEX detection_base_pk ON mart.detection_base (deployment_pk, scientific_name);
CREATE INDEX detection_base_species_idx ON mart.detection_base (scientific_name);

COMMENT ON MATERIALIZED VIEW mart.detection_base IS
    'Internal: animal detections per deployment and species (component insights). Not for the web or apps.';

REVOKE ALL ON mart.detection_base FROM wh_mart, wh_app;
