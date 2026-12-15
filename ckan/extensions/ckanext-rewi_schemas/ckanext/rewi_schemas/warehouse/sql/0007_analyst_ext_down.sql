-- 0007_analyst_ext_down.sql: undo 0007_analyst_ext_up.sql. Outside analysts'
-- logins (roles) are not dropped here: they are cluster-wide, and without
-- this revision they can read nothing.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP VIEW core.v_ext_facility_alias;
DROP VIEW literature.v_ext_paper_dataset;
DROP VIEW catalog.v_ext_paper;
DROP VIEW catalog.v_ext_citation;
DROP VIEW catalog.v_ext_organization;
DROP VIEW catalog.v_ext_package;

DROP POLICY analyst_ext_read ON catalog.package;
DROP POLICY analyst_read ON catalog.package;
DROP POLICY loader_all ON catalog.package;
ALTER TABLE catalog.package DISABLE ROW LEVEL SECURITY;
REVOKE ALL ON catalog.package FROM wh_analyst_ext;

DO $do$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT DISTINCT format('%I.%I', schemaname, tablename)
               FROM pg_policies WHERE policyname = 'analyst_ext_read'
    LOOP
        EXECUTE format('DROP POLICY analyst_ext_read ON %s', t);
        EXECUTE format('REVOKE ALL ON %s FROM wh_analyst_ext', t);
    END LOOP;
END
$do$;

CREATE OR REPLACE FUNCTION core.protect_fact_table(tbl regclass) RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $fn$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('DROP POLICY IF EXISTS loader_all ON %s', tbl);
    EXECUTE format('DROP POLICY IF EXISTS analyst_read ON %s', tbl);
    EXECUTE format('CREATE POLICY loader_all ON %s TO wh_loader USING (true) WITH CHECK (true)', tbl);
    EXECUTE format('CREATE POLICY analyst_read ON %s FOR SELECT TO wh_analyst, wh_owner USING (true)', tbl);
END
$fn$;
REVOKE ALL ON FUNCTION core.protect_fact_table(regclass) FROM PUBLIC;

-- ensure_gps_partition is unchanged in behaviour (protect_fact_table is the
-- difference); nothing to restore.

DROP FUNCTION catalog.ext_package_ids();
DROP FUNCTION catalog.ext_package_ids_for(jsonb);
DROP FUNCTION catalog.jsonb_text_array(jsonb);
DROP TABLE catalog.ext_grant_scope;
ALTER TABLE catalog.organization DROP COLUMN hidden;

REVOKE ALL ON ALL TABLES IN SCHEMA core, literature, effort, mart FROM wh_analyst_ext;
REVOKE USAGE ON SCHEMA catalog, core, camtrap, movement, facility, operations, effort,
    literature, renewable_wildlife_obs, mart FROM wh_analyst_ext;
REVOKE USAGE ON SCHEMA catalog FROM wh_gatekeeper;
