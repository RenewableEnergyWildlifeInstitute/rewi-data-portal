-- Undo 0008_core_sampling_locations_up.sql: the REWI sites, sampling
-- locations and package taxa go back to renewable_wildlife_obs under their
-- original names (site, taxon, and their constraints, indexes and identity
-- sequences), keeping the data, policies and grants.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

COMMENT ON TABLE core.rewi_site IS NULL;
COMMENT ON TABLE core.sampling_location IS NULL;
COMMENT ON TABLE core.sampling_location_habitat IS NULL;
COMMENT ON TABLE core.sampling_location_management IS NULL;
COMMENT ON TABLE core.sampling_location_group IS NULL;
COMMENT ON TABLE core.package_taxon IS NULL;

DO $do$
DECLARE
    r record;
    src CONSTANT text := 'core';
    dst CONSTANT text := 'renewable_wildlife_obs';
    -- Current table -> original table.
    moves CONSTANT text[][] := ARRAY[
        ARRAY['sampling_location_group', 'sampling_location_group'],
        ARRAY['sampling_location_management', 'sampling_location_management'],
        ARRAY['sampling_location_habitat', 'sampling_location_habitat'],
        ARRAY['sampling_location', 'sampling_location'],
        ARRAY['rewi_site', 'site'],
        ARRAY['package_taxon', 'taxon']];
    explicit CONSTANT jsonb := jsonb_build_object(
        'rewi_site_facility_idx', 'plot_site_facility_idx');
    i integer;
    cur_table text;
    old_table text;
    newname text;
BEGIN
    FOR i IN 1 .. array_length(moves, 1) LOOP
        cur_table := moves[i][1];
        old_table := moves[i][2];
        EXECUTE format('ALTER TABLE %I.%I SET SCHEMA %I', src, cur_table, dst);

        FOR r IN
            SELECT c.conname FROM pg_constraint c
             WHERE c.conrelid = format('%I.%I', dst, cur_table)::regclass
             ORDER BY 1
        LOOP
            newname := coalesce(explicit ->> r.conname,
                                CASE WHEN old_table <> cur_table
                                      AND r.conname LIKE replace(cur_table, '_', '\_') || '\_%'
                                     THEN old_table || substr(r.conname, length(cur_table) + 1)
                                     ELSE r.conname END);
            IF newname <> r.conname THEN
                EXECUTE format('ALTER TABLE %I.%I RENAME CONSTRAINT %I TO %I',
                               dst, cur_table, r.conname, newname);
            END IF;
        END LOOP;

        FOR r IN
            SELECT c.relname, c.relkind FROM pg_class c
             WHERE c.relnamespace = dst::regnamespace
               AND ((c.relkind = 'i' AND c.oid IN (
                        SELECT x.indexrelid FROM pg_index x
                         WHERE x.indrelid = format('%I.%I', dst, cur_table)::regclass)
                     AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = c.oid))
                 OR (c.relkind = 'S' AND c.oid IN (
                        SELECT d.objid FROM pg_depend d
                         WHERE d.classid = 'pg_class'::regclass
                           AND d.refclassid = 'pg_class'::regclass
                           AND d.refobjid = format('%I.%I', dst, cur_table)::regclass
                           AND d.deptype IN ('a', 'i'))))
             ORDER BY 1
        LOOP
            newname := coalesce(explicit ->> r.relname,
                                CASE WHEN old_table <> cur_table
                                      AND r.relname LIKE replace(cur_table, '_', '\_') || '\_%'
                                     THEN old_table || substr(r.relname, length(cur_table) + 1)
                                     ELSE r.relname END);
            IF newname <> r.relname THEN
                EXECUTE format('ALTER %s %I.%I RENAME TO %I',
                               CASE r.relkind WHEN 'i' THEN 'INDEX' ELSE 'SEQUENCE' END,
                               dst, r.relname, newname);
            END IF;
        END LOOP;

        IF old_table <> cur_table THEN
            EXECUTE format('ALTER TABLE %I.%I RENAME TO %I', dst, cur_table, old_table);
        END IF;
    END LOOP;

    -- Function bodies and view text back to the original names (after the
    -- tables, as SQL function bodies are checked when they are replaced).
    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p')
           AND p.prosrc ~ 'core\.(sampling_location|rewi_site|package_taxon)\M'
    LOOP
        EXECUTE regexp_replace(regexp_replace(regexp_replace(pg_get_functiondef(r.oid),
            'core\.(sampling_location(_management|_habitat|_group)?)\M',
            'renewable_wildlife_obs.\1', 'g'),
            'core\.rewi_site\M', 'renewable_wildlife_obs.site', 'g'),
            'core\.package_taxon\M', 'renewable_wildlife_obs.taxon', 'g');
    END LOOP;
    FOR r IN
        SELECT c.oid, n.nspname, c.relname, c.reloptions
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind = 'v' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND pg_get_viewdef(c.oid) ~ 'core\.(sampling_location|rewi_site|package_taxon)\M'
    LOOP
        EXECUTE format('CREATE OR REPLACE VIEW %I.%I%s AS %s', r.nspname, r.relname,
                       CASE WHEN r.reloptions IS NULL THEN ''
                            ELSE ' WITH (' || array_to_string(r.reloptions, ', ') || ')' END,
                       regexp_replace(regexp_replace(regexp_replace(pg_get_viewdef(r.oid),
                           'core\.(sampling_location(_management|_habitat|_group)?)\M',
                           'renewable_wildlife_obs.\1', 'g'),
                           'core\.rewi_site\M', 'renewable_wildlife_obs.site', 'g'),
                           'core\.package_taxon\M', 'renewable_wildlife_obs.taxon', 'g'));
    END LOOP;
END
$do$;

COMMENT ON SCHEMA core IS 'Facilities, sites, taxa and boundaries: the cross-domain join keys.';
COMMENT ON SCHEMA renewable_wildlife_obs IS 'REWI Observational surveys (rewi_observational_1_0_0) at solar, wind and transmission sites and their reference sites: sites, sampling locations, surveys with their search effort, observations.';
