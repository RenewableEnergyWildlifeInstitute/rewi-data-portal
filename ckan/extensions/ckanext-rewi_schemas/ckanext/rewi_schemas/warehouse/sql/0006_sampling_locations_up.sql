-- 0006_sampling_locations_up.sql: REWI standards 49dfb52 renamed "location"
-- to "sampling location" (sampling_locations, samplingLocationID,
-- sampling_location_*), the term field crews and data-entry teams use. The
-- Warehouse follows, so analysts meet the same names as in the data-entry
-- workbook. Applied by the alembic revision wh0006_sampling_locations as
-- wh_owner (`ckan rewi-warehouse upgrade`).
--
-- In renewable_wildlife_obs:
--   * tables location, location_habitat, location_management, location_group
--     become sampling_location, sampling_location_habitat, ...;
--   * columns location_pk, location_id, parent_location_id and the tables'
--     own *_pk become sampling_location_pk, sampling_location_id, ... (also
--     on survey and observation);
--   * constraints, indexes and identity sequences follow (a sequence is
--     <table>_<column>_seq, or <table>_pk_seq if that passes 63 characters); each renamed
--     table's unique key is named <table>_natural_key (the generated names
--     would pass 63 characters);
--   * function bodies that name them are rewritten (the dossier's
--     plot_locations domain becomes sampling_locations).
-- Data, row security policies and grants stay (they follow the tables by OID).
--
-- Then two changes of the standard that need the schema:
--   * a sampling location may be in several groups of one type, so the group
--     table's key gains group_id;
--   * sampling_location gains the fencing of sampling_location_facilities.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DO $do$
DECLARE
    r record;
    s CONSTANT text := 'renewable_wildlife_obs';
    newname text;
BEGIN
    -- The old group key (package_id, location_id, group_type) goes; the new
    -- one, with group_id, is added below.
    FOR r IN
        SELECT c.conname FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid
          JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = s AND t.relname = 'location_group' AND c.contype = 'u'
    LOOP
        EXECUTE format('ALTER TABLE %I.location_group DROP CONSTRAINT %I', s, r.conname);
    END LOOP;

    FOR r IN SELECT unnest(ARRAY['location', 'location_habitat', 'location_management',
                                 'location_group']) AS relname
    LOOP
        EXECUTE format('ALTER TABLE %I.%I RENAME TO %I', s, r.relname, 'sampling_' || r.relname);
    END LOOP;

    FOR r IN
        SELECT t.relname, a.attname FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid
          JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = s AND t.relkind IN ('r', 'p') AND a.attnum > 0
           AND NOT a.attisdropped AND a.attname LIKE '%location%'
           AND a.attname NOT LIKE '%sampling\_location%'
    LOOP
        EXECUTE format('ALTER TABLE %I.%I RENAME COLUMN %I TO %I', s, r.relname, r.attname,
                       replace(r.attname, 'location', 'sampling_location'));
    END LOOP;

    FOR r IN
        SELECT t.relname, c.conname, c.contype FROM pg_constraint c
          JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
         WHERE n.nspname = s AND c.conname LIKE '%location%'
           AND c.conname NOT LIKE '%sampling\_location%'
    LOOP
        newname := CASE WHEN r.contype = 'u' AND r.relname LIKE 'sampling\_location%'
                        THEN r.relname || '_natural_key'
                        ELSE replace(r.conname, 'location', 'sampling_location') END;
        IF length(newname) > 63 THEN
            RAISE EXCEPTION 'constraint name % is too long', newname;
        END IF;
        EXECUTE format('ALTER TABLE %I.%I RENAME CONSTRAINT %I TO %I', s, r.relname,
                       r.conname, newname);
    END LOOP;

    -- Identity sequences are named after their (already renamed) table and
    -- column, as PostgreSQL names them, or <table>_pk_seq when that would
    -- pass 63 characters (sampling_location_management's would).
    FOR r IN
        SELECT c.relname, t.relname AS owner, a.attname AS col
          FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
          JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = c.oid
                          AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
          JOIN pg_class t ON t.oid = d.refobjid
          JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
         WHERE n.nspname = s AND c.relkind = 'S' AND c.relname LIKE '%location%'
           AND c.relname NOT LIKE '%sampling\_location%'
    LOOP
        newname := r.owner || '_' || r.col || '_seq';
        IF length(newname) > 63 THEN
            newname := r.owner || '_pk_seq';
        END IF;
        EXECUTE format('ALTER SEQUENCE %I.%I RENAME TO %I', s, r.relname, newname);
    END LOOP;

    FOR r IN
        SELECT c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = s AND c.relkind IN ('i', 'S') AND c.relname LIKE '%location%'
           AND c.relname NOT LIKE '%sampling\_location%'
    LOOP
        newname := CASE WHEN r.relname LIKE 'plot\_location%'
                        THEN 'sampling_location' || replace(substr(r.relname, 14), 'location',
                                                            'sampling_location')
                        ELSE replace(r.relname, 'location', 'sampling_location') END;
        IF length(newname) > 63 THEN
            RAISE EXCEPTION 'name % is too long', newname;
        END IF;
        EXECUTE format('ALTER %s %I.%I RENAME TO %I',
                       CASE r.relkind WHEN 'i' THEN 'INDEX' ELSE 'SEQUENCE' END,
                       s, r.relname, newname);
    END LOOP;

    FOR r IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
           AND p.prokind IN ('f', 'p')
           AND p.prosrc LIKE '%renewable\_wildlife\_obs.location%'
    LOOP
        EXECUTE replace(replace(replace(pg_get_functiondef(r.oid),
            'renewable_wildlife_obs.location', 'renewable_wildlife_obs.sampling_location'),
            'l.location_id', 'l.sampling_location_id'),
            '''plot_locations''', '''sampling_locations''');
    END LOOP;
END
$do$;

ALTER TABLE renewable_wildlife_obs.sampling_location_group
    ADD CONSTRAINT sampling_location_group_natural_key
    UNIQUE (package_id, sampling_location_id, group_type, group_id);

-- Fencing between the sampling location and outside the infrastructure
-- (fence-types and fence-gap-types vocabularies; size of the largest gap).
ALTER TABLE renewable_wildlife_obs.sampling_location
    ADD COLUMN fence_type text,
    ADD COLUMN fence_height_m double precision,
    ADD COLUMN fence_gaps text,
    ADD COLUMN fence_gap_width_m double precision,
    ADD COLUMN fence_gap_height_m double precision,
    ADD COLUMN fence_gap_comments text;

COMMENT ON SCHEMA renewable_wildlife_obs IS 'REWI Observational surveys (rewi_observational_1_0_0) at solar, wind and transmission sites and their reference sites: sites, sampling locations, surveys with their search effort, observations.';
