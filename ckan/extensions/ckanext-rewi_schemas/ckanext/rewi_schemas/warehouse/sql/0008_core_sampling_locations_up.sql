-- 0008_core_sampling_locations_up.sql: the REWI sites, sampling locations
-- and package taxa become shared core tables. REWI Observational, REWI
-- Camera Trap and REWI Passive Acoustic packages share the standard's sites,
-- site_facilities, sampling_locations (with their dimensions, facilities,
-- solar arrays, habitats, management and groups) and taxa, so their rows
-- live in one place, keyed to each package, whatever the package type.
-- Applied by the alembic revision wh0008_core_sampling_locations as wh_owner
-- (`ckan rewi-warehouse upgrade`).
--
-- From renewable_wildlife_obs to core (ALTER TABLE ... SET SCHEMA, so data,
-- identity sequences, indexes, constraints, row-security policies and
-- grants move with the tables, and the foreign keys of survey and
-- observation follow them by OID):
--   * sampling_location, sampling_location_habitat,
--     sampling_location_management, sampling_location_group: same names;
--   * site becomes core.rewi_site and taxon core.package_taxon (core.site,
--     the cross-domain sampling sites, and core.taxon, the GBIF backbone,
--     exist already). Their constraints, indexes and identity sequences are
--     renamed after the table first (site_pkey -> rewi_site_pkey, ...), so
--     nothing collides with core's own; plot_site_facility_idx becomes
--     rewi_site_facility_idx.
-- Column names stay (site_pk, taxon_pk, sampling_location_pk, ...).
--
-- Every name is checked against the 63-character limit and against what
-- core already holds before anything moves. Function bodies and view text
-- that name the old tables are rewritten (the dossier's sampling_locations
-- domain), matching whole names only. Each moved table then gets its three
-- row-security policies again (core.protect_fact_table) and its grants.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DO $do$
DECLARE
    r record;
    t record;
    src CONSTANT text := 'renewable_wildlife_obs';
    dst CONSTANT text := 'core';
    -- Old table -> new table, in an order where parents come last (the
    -- order does not matter to SET SCHEMA; it keeps the log readable).
    moves CONSTANT text[][] := ARRAY[
        ARRAY['sampling_location_group', 'sampling_location_group'],
        ARRAY['sampling_location_management', 'sampling_location_management'],
        ARRAY['sampling_location_habitat', 'sampling_location_habitat'],
        ARRAY['sampling_location', 'sampling_location'],
        ARRAY['site', 'rewi_site'],
        ARRAY['taxon', 'package_taxon']];
    -- Names that do not start with their table's.
    explicit CONSTANT jsonb := jsonb_build_object(
        'plot_site_facility_idx', 'rewi_site_facility_idx');
    i integer;
    old_table text;
    new_table text;
    newname text;
BEGIN
    FOR i IN 1 .. array_length(moves, 1) LOOP
        old_table := moves[i][1];
        new_table := moves[i][2];
        IF to_regclass(format('%I.%I', src, old_table)) IS NULL THEN
            RAISE EXCEPTION 'table %.% is missing', src, old_table;
        END IF;
        IF to_regclass(format('%I.%I', dst, new_table)) IS NOT NULL THEN
            RAISE EXCEPTION 'table %.% exists already', dst, new_table;
        END IF;

        -- Constraints (renaming one that has an index renames the index).
        FOR r IN
            SELECT c.conname FROM pg_constraint c
             WHERE c.conrelid = format('%I.%I', src, old_table)::regclass
             ORDER BY 1
        LOOP
            newname := coalesce(explicit ->> r.conname,
                                CASE WHEN old_table <> new_table
                                      AND r.conname LIKE replace(old_table, '_', '\_') || '\_%'
                                     THEN new_table || substr(r.conname, length(old_table) + 1)
                                     ELSE r.conname END);
            IF length(newname) > 63 THEN
                RAISE EXCEPTION 'constraint name % is too long', newname;
            END IF;
            IF newname <> r.conname THEN
                EXECUTE format('ALTER TABLE %I.%I RENAME CONSTRAINT %I TO %I',
                               src, old_table, r.conname, newname);
            END IF;
        END LOOP;

        -- Indexes without a constraint, and identity sequences.
        FOR r IN
            SELECT c.relname, c.relkind FROM pg_class c
             WHERE c.relnamespace = src::regnamespace
               AND ((c.relkind = 'i' AND c.oid IN (
                        SELECT x.indexrelid FROM pg_index x
                         WHERE x.indrelid = format('%I.%I', src, old_table)::regclass)
                     AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = c.oid))
                 OR (c.relkind = 'S' AND c.oid IN (
                        SELECT d.objid FROM pg_depend d
                         WHERE d.classid = 'pg_class'::regclass
                           AND d.refclassid = 'pg_class'::regclass
                           AND d.refobjid = format('%I.%I', src, old_table)::regclass
                           AND d.deptype IN ('a', 'i'))))
             ORDER BY 1
        LOOP
            newname := coalesce(explicit ->> r.relname,
                                CASE WHEN old_table <> new_table
                                      AND r.relname LIKE replace(old_table, '_', '\_') || '\_%'
                                     THEN new_table || substr(r.relname, length(old_table) + 1)
                                     ELSE r.relname END);
            IF length(newname) > 63 THEN
                RAISE EXCEPTION 'name % is too long', newname;
            END IF;
            IF newname <> r.relname THEN
                EXECUTE format('ALTER %s %I.%I RENAME TO %I',
                               CASE r.relkind WHEN 'i' THEN 'INDEX' ELSE 'SEQUENCE' END,
                               src, r.relname, newname);
            END IF;
        END LOOP;

        IF new_table <> old_table THEN
            EXECUTE format('ALTER TABLE %I.%I RENAME TO %I', src, old_table, new_table);
        END IF;

        -- Nothing the table takes along (itself, its row type, indexes,
        -- sequences) may already be in core.
        FOR r IN
            SELECT c.relname FROM pg_class c
             WHERE c.relnamespace = src::regnamespace
               AND (c.oid = format('%I.%I', src, new_table)::regclass
                    OR c.oid IN (SELECT x.indexrelid FROM pg_index x
                                  WHERE x.indrelid = format('%I.%I', src, new_table)::regclass)
                    OR c.oid IN (SELECT d.objid FROM pg_depend d
                                  WHERE d.classid = 'pg_class'::regclass
                                    AND d.refclassid = 'pg_class'::regclass
                                    AND d.refobjid = format('%I.%I', src, new_table)::regclass
                                    AND d.deptype IN ('a', 'i')))
        LOOP
            IF EXISTS (SELECT 1 FROM pg_class c WHERE c.relnamespace = dst::regnamespace
                                                  AND c.relname = r.relname)
               OR EXISTS (SELECT 1 FROM pg_type y WHERE y.typnamespace = dst::regnamespace
                                                    AND y.typname = r.relname) THEN
                RAISE EXCEPTION '%.% exists already', dst, r.relname;
            END IF;
        END LOOP;

        EXECUTE format('ALTER TABLE %I.%I SET SCHEMA %I', src, new_table, dst);

        -- The three policies (staff, loader, outside analysts' grant) and
        -- the grants, as for every fact table.
        PERFORM core.protect_fact_table(format('%I.%I', dst, new_table)::regclass);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I.%I TO wh_loader',
                       dst, new_table);
        EXECUTE format('GRANT SELECT ON %I.%I TO wh_analyst', dst, new_table);
        FOR t IN
            SELECT c.relname FROM pg_class c
              JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = c.oid
                              AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
             WHERE c.relkind = 'S'
               AND d.refobjid = format('%I.%I', dst, new_table)::regclass
        LOOP
            EXECUTE format('GRANT SELECT, USAGE ON SEQUENCE %I.%I TO wh_loader', dst, t.relname);
        END LOOP;
    END LOOP;

    -- Function bodies and view text that name the moved tables. Whole
    -- names only (\M: no longer table name continues), so core.site and
    -- renewable_wildlife_obs.survey stay as they are.
    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p')
           AND p.prosrc ~ 'renewable_wildlife_obs\.(sampling_location|site|taxon)\M'
    LOOP
        EXECUTE regexp_replace(regexp_replace(regexp_replace(pg_get_functiondef(r.oid),
            'renewable_wildlife_obs\.(sampling_location(_management|_habitat|_group)?)\M',
            'core.\1', 'g'),
            'renewable_wildlife_obs\.site\M', 'core.rewi_site', 'g'),
            'renewable_wildlife_obs\.taxon\M', 'core.package_taxon', 'g');
    END LOOP;
    FOR r IN
        SELECT c.oid, n.nspname, c.relname, c.reloptions
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind = 'v' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND pg_get_viewdef(c.oid) ~ 'renewable_wildlife_obs\.(sampling_location|site|taxon)\M'
    LOOP
        -- CREATE OR REPLACE VIEW resets the options it is not given, so pass
        -- the view's own (security_invoker) back.
        EXECUTE format('CREATE OR REPLACE VIEW %I.%I%s AS %s', r.nspname, r.relname,
                       CASE WHEN r.reloptions IS NULL THEN ''
                            ELSE ' WITH (' || array_to_string(r.reloptions, ', ') || ')' END,
                       regexp_replace(regexp_replace(regexp_replace(pg_get_viewdef(r.oid),
                           'renewable_wildlife_obs\.(sampling_location(_management|_habitat|_group)?)\M',
                           'core.\1', 'g'),
                           'renewable_wildlife_obs\.site\M', 'core.rewi_site', 'g'),
                           'renewable_wildlife_obs\.taxon\M', 'core.package_taxon', 'g'));
    END LOOP;
END
$do$;

COMMENT ON TABLE core.rewi_site IS
    'Sites of REWI packages (sites with their site_facilities), one row per package and siteID.';
COMMENT ON TABLE core.sampling_location IS
    'Sampling locations of REWI packages, with their dimensions, facility details, solar arrays and fencing; one row per package and samplingLocationID.';
COMMENT ON TABLE core.sampling_location_habitat IS
    'Habitat classes of REWI sampling locations (sampling_location_habitats).';
COMMENT ON TABLE core.sampling_location_management IS
    'Vegetation management of REWI sampling locations over time (sampling_location_management).';
COMMENT ON TABLE core.sampling_location_group IS
    'Groups of REWI sampling locations (sampling_location_groups).';
COMMENT ON TABLE core.package_taxon IS
    'Taxon list of each REWI package (taxa), verbatim, with the core.taxon match.';
COMMENT ON SCHEMA core IS 'Facilities, sites, taxa and boundaries: the cross-domain join keys; the sites, sampling locations and taxon lists of REWI packages.';
COMMENT ON SCHEMA renewable_wildlife_obs IS 'REWI Observational surveys (rewi_observational_1_0_0) at solar, wind and transmission sites and their reference sites: surveys with their search effort, observations. Their sites, sampling locations and taxa are in core (rewi_site, sampling_location*, package_taxon).';
