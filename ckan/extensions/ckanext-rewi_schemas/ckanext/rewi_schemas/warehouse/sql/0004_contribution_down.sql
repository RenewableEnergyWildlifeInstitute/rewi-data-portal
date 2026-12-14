-- 0004_contribution_down.sql: undo 0004_contribution_up.sql (alembic
-- downgrade). Withdrawn and refused loads become retracted and failed.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

DROP VIEW catalog.v_warehouse_package;
DROP VIEW catalog.v_loadable_package;
DROP FUNCTION catalog.loadable(boolean, date, text);
DROP FUNCTION catalog.is_embargoed(date);

ALTER TABLE lineage.load_run DROP CONSTRAINT load_run_status_check;
UPDATE lineage.load_run SET status = 'retracted' WHERE status = 'withdrawn';
UPDATE lineage.load_run SET status = 'failed' WHERE status = 'refused';
ALTER TABLE lineage.load_run ADD CONSTRAINT load_run_status_check
    CHECK (status IN ('running', 'succeeded', 'failed', 'superseded', 'retracted'));

ALTER TABLE catalog.package DROP COLUMN embargo_until;
