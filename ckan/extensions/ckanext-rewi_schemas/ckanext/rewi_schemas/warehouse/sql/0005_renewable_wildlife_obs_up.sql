-- 0005_renewable_wildlife_obs_up.sql: the solar_obs schema becomes
-- renewable_wildlife_obs. The REWI standards renamed REWI Solar
-- Observational to REWI Observational, whose observations span solar, wind
-- and transmission sites (portal type rewi_observational_1_0_0). Applied by
-- the alembic revision wh0005_renewable_wildlife_obs as wh_owner (`ckan
-- rewi-warehouse upgrade`).
--
-- The data stay where they are: ALTER SCHEMA ... RENAME keeps every table,
-- row, index, sequence, row-security policy, grant and default privilege,
-- and views and foreign keys follow the tables by OID. What names the schema
-- in text is rewritten: function bodies (the R3 dossier functions) and view
-- text (the source_table literal of effort.v_all_effort). Both are found in
-- the catalog rather than written out here, so this works whatever earlier
-- revisions left in those bodies.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

ALTER SCHEMA solar_obs RENAME TO renewable_wildlife_obs;
COMMENT ON SCHEMA renewable_wildlife_obs IS 'REWI Observational surveys (rewi_observational_1_0_0) at solar, wind and transmission sites and their reference sites: sites, locations, surveys with their search effort, observations.';

DO $do$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p') AND p.prosrc LIKE '%solar\_obs.%'
    LOOP
        EXECUTE replace(pg_get_functiondef(r.oid), 'solar_obs.', 'renewable_wildlife_obs.');
    END LOOP;
    FOR r IN
        SELECT c.oid, n.nspname, c.relname, c.reloptions
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind = 'v' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND pg_get_viewdef(c.oid) LIKE '%solar\_obs.%'
    LOOP
        -- CREATE OR REPLACE VIEW resets the options it is not given, so pass
        -- the view's own (security_invoker) back.
        EXECUTE format('CREATE OR REPLACE VIEW %I.%I%s AS %s', r.nspname, r.relname,
                       CASE WHEN r.reloptions IS NULL THEN ''
                            ELSE ' WITH (' || array_to_string(r.reloptions, ', ') || ')' END,
                       replace(pg_get_viewdef(r.oid), 'solar_obs.', 'renewable_wildlife_obs.'));
    END LOOP;
END
$do$;
