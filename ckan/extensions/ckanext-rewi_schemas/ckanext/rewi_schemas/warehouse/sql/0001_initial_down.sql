-- 0001_initial_down.sql: undo 0001_initial_up.sql (alembic downgrade).
-- Drops every Warehouse schema, including mart objects component insights
-- created, and the default privileges, leaving rewi_evidence as initdb made
-- it. The Warehouse is derived data: `ckan rewi-warehouse rebuild` refills it.

SET LOCAL search_path = pg_catalog, public;
SET LOCAL client_min_messages = warning;

ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM wh_loader;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA
    catalog, core, camtrap, movement, facility, operations, effort, literature, lineage, covariates
    REVOKE USAGE, SELECT ON SEQUENCES FROM wh_loader;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA mart
    REVOKE SELECT ON TABLES FROM wh_mart, wh_app;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    REVOKE SELECT ON TABLES FROM wh_app;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    REVOKE SELECT, INSERT, UPDATE ON TABLES FROM wh_trainer;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA sim, covariates
    REVOKE USAGE, SELECT ON SEQUENCES FROM wh_trainer;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner IN SCHEMA catalog, core, camtrap, movement, facility,
    operations, effort, literature, lineage, covariates, mart, sim
    REVOKE SELECT ON TABLES FROM wh_analyst;
ALTER DEFAULT PRIVILEGES FOR ROLE wh_owner GRANT EXECUTE ON FUNCTIONS TO PUBLIC;

DROP SCHEMA mart CASCADE;
DROP SCHEMA sim CASCADE;
DROP SCHEMA covariates CASCADE;
DROP SCHEMA staging CASCADE;
DROP SCHEMA literature CASCADE;
DROP SCHEMA effort CASCADE;
DROP SCHEMA operations CASCADE;
DROP SCHEMA facility CASCADE;
DROP SCHEMA movement CASCADE;
DROP SCHEMA camtrap CASCADE;
DROP SCHEMA lineage CASCADE;
DROP SCHEMA catalog CASCADE;
DROP SCHEMA core CASCADE;
