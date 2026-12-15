-- 0005_renewable_wildlife_obs_down.sql: renewable_wildlife_obs back to
-- solar_obs, keeping the data (the reverse of the up file).

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

ALTER SCHEMA renewable_wildlife_obs RENAME TO solar_obs;
COMMENT ON SCHEMA solar_obs IS 'REWI Solar Observational surveys (rewi_solar_observational_1_0_0): sites, locations, surveys with their search effort, observations.';

DO $do$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p') AND p.prosrc LIKE '%renewable\_wildlife\_obs.%'
    LOOP
        EXECUTE replace(pg_get_functiondef(r.oid), 'renewable_wildlife_obs.', 'solar_obs.');
    END LOOP;
    FOR r IN
        SELECT c.oid, n.nspname, c.relname, c.reloptions
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind = 'v' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND pg_get_viewdef(c.oid) LIKE '%renewable\_wildlife\_obs.%'
    LOOP
        EXECUTE format('CREATE OR REPLACE VIEW %I.%I%s AS %s', r.nspname, r.relname,
                       CASE WHEN r.reloptions IS NULL THEN ''
                            ELSE ' WITH (' || array_to_string(r.reloptions, ', ') || ')' END,
                       replace(pg_get_viewdef(r.oid), 'renewable_wildlife_obs.', 'solar_obs.'));
    END LOOP;
END
$do$;
