-- 070_public_stats.sql: the portal's headline numbers (R24; /insights and
-- the home-page stat cards; architecture.md 10.2).
--
-- rewi-mart: mart.public_stats
--
-- One row. Tier rules:
--   * species detected, camera-trap days, deployments and GPS fixes come
--     from PUBLIC rows only;
--   * every other dataset count is of discoverable datasets (PUBLIC and
--     META-ONLY, whose metadata is public anyway, R2);
--   * datasets_by_tier also states how many PRIVATE datasets exist, as a
--     single national number: it says nothing about any one of them.
-- Key names match what component theme's stat cards look for (datasets,
-- projects, papers, organizations, states, species, trap_days, gps_fixes).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP MATERIALIZED VIEW IF EXISTS mart.public_stats CASCADE;

CREATE MATERIALIZED VIEW mart.public_stats AS
WITH active AS (
    SELECT * FROM catalog.package WHERE state = 'active' AND type = 'dataset'
), disc AS (
    SELECT * FROM active WHERE access_tier IN ('public', 'meta_only')
), pub_dep AS (
    SELECT * FROM mart.deployment_base WHERE is_public
)
SELECT 1 AS id,
       (SELECT count(*) FROM disc)::integer AS datasets,
       (SELECT coalesce(jsonb_object_agg(tier, n ORDER BY tier), '{}'::jsonb)
          FROM (SELECT coalesce(access_tier, 'unknown') AS tier, count(*) AS n
                  FROM active GROUP BY 1) x) AS datasets_by_tier,
       (SELECT coalesce(jsonb_object_agg(ptype, n ORDER BY ptype), '{}'::jsonb)
          FROM (SELECT coalesce(package_type, 'unknown') AS ptype, count(*) AS n
                  FROM disc GROUP BY 1) x) AS datasets_by_type,
       (SELECT coalesce(jsonb_object_agg(status, n ORDER BY status), '{}'::jsonb)
          FROM (SELECT coalesce(validation_status, 'unknown') AS status, count(*) AS n
                  FROM disc GROUP BY 1) x) AS datasets_by_validation,
       (SELECT count(DISTINCT owner_org_id) FROM disc)::integer AS organizations,
       (SELECT count(*) FROM catalog.project
         WHERE state = 'active' AND NOT private
           AND coalesce(access_tier, 'public') <> 'private')::integer AS projects,
       (SELECT count(*) FROM catalog.paper WHERE state = 'active')::integer AS papers,
       (SELECT count(DISTINCT sf) FROM disc, unnest(disc.state_fips) AS sf)::integer AS states,
       (SELECT count(*)
          FROM core.facility f
          LEFT JOIN catalog.package fp ON fp.id = f.package_id
         WHERE f.package_id IS NULL
            OR (fp.state = 'active' AND fp.access_tier IN ('public', 'meta_only')))::integer AS facilities,
       (SELECT count(DISTINCT x.scientific_name)
          FROM mart.detection_base x
          JOIN pub_dep d ON d.deployment_pk = x.deployment_pk)::integer AS species,
       (SELECT round(coalesce(sum(camera_days), 0), 1) FROM pub_dep) AS trap_days,
       (SELECT count(*) FROM pub_dep)::integer AS deployments,
       (SELECT coalesce(sum(n_gps_fixes), 0) FROM mart.package_effort WHERE is_public)::bigint AS gps_fixes,
       now() AS refreshed_at;

CREATE UNIQUE INDEX public_stats_pk ON mart.public_stats (id);

COMMENT ON MATERIALIZED VIEW mart.public_stats IS
    'Headline statistics; species, trap-days and fixes from PUBLIC rows only (component insights, R24).';

GRANT SELECT ON mart.public_stats TO wh_mart, wh_app, wh_analyst_ext;
