-- Undo 0006_sampling_locations_up.sql: the original names come back exactly.
-- Fails if a package has put one sampling location in two groups of the
-- same type (the old key forbids it): delete or reload such packages first.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

ALTER TABLE renewable_wildlife_obs.sampling_location
    DROP COLUMN fence_gap_comments,
    DROP COLUMN fence_gap_height_m,
    DROP COLUMN fence_gap_width_m,
    DROP COLUMN fence_gaps,
    DROP COLUMN fence_height_m,
    DROP COLUMN fence_type;
ALTER TABLE renewable_wildlife_obs.sampling_location_group
    DROP CONSTRAINT sampling_location_group_natural_key;

DO $do$
DECLARE
    r record;
    s CONSTANT text := 'renewable_wildlife_obs';
    originals CONSTANT jsonb := jsonb_build_object(
        'sampling_location_natural_key', 'location_package_id_location_id_key',
        'sampling_location_habitat_natural_key',
            'location_habitat_package_id_location_id_habitat_class_key',
        'sampling_location_management_natural_key',
            'location_management_package_id_location_id_valid_from_key');
BEGIN
    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p')
           AND p.prosrc LIKE '%renewable\_wildlife\_obs.sampling\_location%'
    LOOP
        EXECUTE replace(replace(replace(pg_get_functiondef(r.oid),
            'renewable_wildlife_obs.sampling_location', 'renewable_wildlife_obs.location'),
            'l.sampling_location_id', 'l.location_id'),
            '''sampling_locations''', '''plot_locations''');
    END LOOP;

    -- Identity sequences get back PostgreSQL's names from their table and
    -- column before those are renamed back (the upgrade may have shortened them).
    FOR r IN
        SELECT c.relname, t.relname AS owner, a.attname AS col
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
          JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = c.oid
                          AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
          JOIN pg_class t ON t.oid = d.refobjid
          JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
         WHERE n.nspname = s AND c.relkind = 'S' AND c.relname LIKE '%sampling\_location%'
    LOOP
        EXECUTE format('ALTER SEQUENCE %I.%I RENAME TO %I', s, r.relname,
                       replace(r.owner, 'sampling_location', 'location') || '_'
                       || replace(r.col, 'sampling_location', 'location') || '_seq');
    END LOOP;

    FOR r IN
        SELECT c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = s AND c.relkind IN ('i', 'S') AND c.relname LIKE '%sampling\_location%'
           AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = c.oid)
    LOOP
        EXECUTE format('ALTER %s %I.%I RENAME TO %I',
                       CASE r.relkind WHEN 'i' THEN 'INDEX' ELSE 'SEQUENCE' END, s, r.relname,
                       CASE WHEN r.relkind = 'i' AND r.relname LIKE 'sampling\_location%'
                            THEN 'plot_location' || replace(substr(r.relname, 18),
                                                            'sampling_location', 'location')
                            ELSE replace(r.relname, 'sampling_location', 'location') END);
    END LOOP;

    FOR r IN
        SELECT t.relname, c.conname FROM pg_constraint c
          JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = s AND c.conname LIKE '%sampling\_location%'
    LOOP
        EXECUTE format('ALTER TABLE %I.%I RENAME CONSTRAINT %I TO %I', s, r.relname, r.conname,
                       coalesce(originals ->> r.conname,
                                replace(r.conname, 'sampling_location', 'location')));
    END LOOP;

    FOR r IN
        SELECT t.relname, a.attname FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid
          JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = s AND t.relkind IN ('r', 'p') AND a.attnum > 0
           AND NOT a.attisdropped AND a.attname LIKE '%sampling\_location%'
    LOOP
        EXECUTE format('ALTER TABLE %I.%I RENAME COLUMN %I TO %I', s, r.relname, r.attname,
                       replace(r.attname, 'sampling_location', 'location'));
    END LOOP;

    FOR r IN SELECT unnest(ARRAY['sampling_location', 'sampling_location_habitat',
                                 'sampling_location_management', 'sampling_location_group'])
                    AS relname
    LOOP
        EXECUTE format('ALTER TABLE %I.%I RENAME TO %I', s, r.relname, substr(r.relname, 10));
    END LOOP;
END
$do$;

ALTER TABLE renewable_wildlife_obs.location_group
    ADD CONSTRAINT location_group_package_id_location_id_group_type_key
    UNIQUE (package_id, location_id, group_type);

COMMENT ON SCHEMA renewable_wildlife_obs IS 'REWI Observational surveys (rewi_observational_1_0_0) at solar, wind and transmission sites and their reference sites: sites, locations, surveys with their search effort, observations.';
