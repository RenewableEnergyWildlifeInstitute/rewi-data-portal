-- 0004_contribution_up.sql: Evidence Warehouse contribution and embargo
-- (architecture.md 5.2-5.3 and 6.7, client decisions 2026-12-14).
--
-- Only eligible datasets are loaded: contributed (allow_aggregate_use, which
-- the catalog mirror already forces for Public data and facility
-- registers), not under embargo, and valid. The Python twin of these rules
-- is warehouse/eligibility.py; keep them in step.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

-- The dataset's rewi_embargo_until. The embargo ends at 00:00 UTC on the
-- date: embargoed while today's UTC date is before it.
ALTER TABLE catalog.package ADD COLUMN embargo_until date;

-- withdrawn: the dataset stopped contributing or went under embargo; its
-- rows were deleted and its catalog row kept (warehouse.withdraw).
-- refused: the dataset lost its eligibility while the load ran; the load
-- wrote nothing and the previous state stands.
ALTER TABLE lineage.load_run DROP CONSTRAINT load_run_status_check;
ALTER TABLE lineage.load_run ADD CONSTRAINT load_run_status_check
    CHECK (status IN ('running', 'succeeded', 'failed', 'superseded', 'retracted',
                      'withdrawn', 'refused'));

CREATE FUNCTION catalog.is_embargoed(embargo_until date) RETURNS boolean
    LANGUAGE sql STABLE PARALLEL SAFE
    SET search_path = pg_catalog
AS $fn$
    SELECT embargo_until IS NOT NULL
           AND (now() AT TIME ZONE 'UTC')::date < embargo_until
$fn$;
COMMENT ON FUNCTION catalog.is_embargoed(date) IS
    'True until 00:00 UTC on embargo_until (warehouse/eligibility.py is_embargoed).';

CREATE FUNCTION catalog.loadable(contributed boolean, embargo_until date,
                                 validation_status text) RETURNS boolean
    LANGUAGE sql STABLE PARALLEL SAFE
    SET search_path = pg_catalog
AS $fn$
    SELECT coalesce(contributed, false)
           AND NOT catalog.is_embargoed(embargo_until)
           AND coalesce(validation_status = 'success', false)
$fn$;
COMMENT ON FUNCTION catalog.loadable(boolean, date, text) IS
    'Contributed, not embargoed and valid: may be promoted (warehouse/eligibility.py loadable).';

-- Datasets that may be promoted (the nightly reconcile promotes those
-- without a current load).
CREATE VIEW catalog.v_loadable_package AS
SELECT p.*
  FROM catalog.package p
 WHERE p.state = 'active' AND p.type = 'dataset'
   AND catalog.loadable(p.allow_aggregate_use, p.embargo_until, p.validation_status);
COMMENT ON VIEW catalog.v_loadable_package IS
    'Datasets that may be loaded: contributed, not embargoed, valid (architecture.md 6.7).';

-- Datasets with a current load that may keep it: what the marts count. A
-- failed re-validation does not take a dataset out (the last good load stays
-- current, architecture.md 5.2 step 5); stopping contribution or an embargo
-- does, even before the withdrawal job has run.
CREATE VIEW catalog.v_warehouse_package AS
SELECT p.id AS package_id, r.load_id
  FROM catalog.package p
  JOIN lineage.load_run r ON r.package_id = p.id AND r.status = 'succeeded'
 WHERE p.state = 'active' AND p.type = 'dataset'
   AND p.allow_aggregate_use
   AND NOT catalog.is_embargoed(p.embargo_until);
COMMENT ON VIEW catalog.v_warehouse_package IS
    'Contributed, not embargoed datasets with a current load: what the marts count (architecture.md 6.7).';

GRANT EXECUTE ON FUNCTION catalog.is_embargoed(date),
    catalog.loadable(boolean, date, text) TO wh_loader, wh_analyst;
GRANT SELECT ON catalog.v_loadable_package, catalog.v_warehouse_package
    TO wh_loader, wh_analyst;
