# Warehouse schema

The REWI Wildlife Evidence Warehouse is the database `rewi_evidence`, with
one schema per domain (architecture.md 1.3). Why it is one database and not
several is explained in
[Evidence Warehouse](../maintainer/warehouse.md#name-and-design-decision-r3-r4).
The DDL lives in alembic revisions under `ext/warehouse/alembic/versions/`
and is applied by `ckan rewi-warehouse upgrade` as `wh_owner`.

The diagrams below are drawn from the live database by `docs/tools/erd.py`
(see [Documentation](docs.md#warehouse-erd)), so they show the migrations as
they are. Regenerate them after every migration.

## Conventions

- **Lineage columns** on every row-level domain table: `package_id uuid NOT
  NULL`, `resource_id uuid`, `owner_org_id uuid`, `load_id bigint NOT
  NULL`, `src_row int`. `load_id` points at `lineage.load_run`. The loader
  replaces a package's slice of every target table in one transaction, keyed
  on `package_id`.
- **Keys:** a surrogate `bigint` primary key plus `UNIQUE (package_id,
  <source key>)`, because source identifiers such as a Camtrap
  `deploymentID` are unique only within one package.
- **`facility_id`** (`core.facility`) is the cross-domain join key. It is set
  at deployment and tag-deployment level, with `facility_match` (`explicit`,
  `alias`, `spatial`, `none`) recording how it was found.
- **Taxa** resolve to `core.taxon` against the GBIF backbone. Unresolved
  names keep `taxon_id NULL` and their verbatim name.
- **Geometry**: 4326 for points, 5070 (CONUS Albers) for areas and
  distances.
- **Row security:** every domain fact table has `ENABLE` + `FORCE ROW LEVEL
  SECURITY` with exactly two policies, `loader_all` (`wh_loader`) and
  `analyst_read` (`wh_analyst`, `SELECT`). Roles are described in
  [Evidence Warehouse → Roles](../maintainer/warehouse.md#roles).

## Schemas

| Schema | Tables | Notes |
|---|---|---|
| `catalog` | `package`, `organization`, `project`, `paper` | Metadata mirror of **every** CKAN dataset, including unvalidated and harvested ones; no content (R10). `package.study_id` is the study of the 5/3 rule. |
| `core` | `facility`, `facility_alias`, `site`, `taxon`, `taxon_match`, `us_state`, `us_county`, `bcr`, `ecoregion_l3`; view `v_facility_public` | Shared dimensions. `v_facility_public` shows non-confidential facilities and `geom_public` only. |
| `camtrap` | `deployment`, `media`, `observation` | Camtrap DP 1.0.2 columns plus `site_id`, `facility_id`, `facility_match`. Media files are never stored. |
| `movement` | `animal`, `tag`, `tag_deployment`, `gps_fix` | Movebank attribute names. `gps_fix` is partitioned by year (`gps_fix_2023`, ...) with a BRIN index. |
| `facility` | `characteristics` (dated versions), `infrastructure_unit` | The simulator's "Y" vocabulary |
| `operations` | `schedule` | Curtailment, mowing, grazing, ... with optional `rrule` |
| `effort` | `survey_effort`; views `v_camtrap_effort`, `v_all_effort` | Camera-trap effort is derived from deployments |
| `literature` | `paper_dataset`, `paper_project`, `paper_facility`, `paper_taxon` | Link tables synced from CKAN papers |
| `lineage` | `load_run`, `resource_version`, `unvalidated_blob`, `external_identifier`, `unresolved_facility` | Loads, archived inputs (sha256), unvalidated file hashes, crosswalk identifiers, the facility review queue |
| `staging` | `r<load_id>_<role>` | Per-load scratch, dropped after each load |
| `covariates` | `definition`, `site_covariate`, `cache_index` | Written by `r-batch` |
| `mart` | materialized views and `SECURITY DEFINER` functions; `build_info` | The only schema the web and the apps read. See [Insights marts](../maintainer/insights.md). |
| `sim` | `model_run`, `model_species`, `prediction_cache` | Simulator models |

`lineage.load_run` has `CHECK (package_type <> 'unvalidated')`, the third
of the three guards that keep unvalidated data out of tables (R10).

## The canonical R3 query

`core.facility_dossier(facility_id uuid)` returns one count per domain for a
facility. Each count is an independent sub-select, so there is no join
fan-out:

```sql
SELECT 'camtrap_observations', count(*) FROM camtrap.observation o
  JOIN camtrap.deployment d ON d.deployment_pk = o.deployment_pk WHERE d.facility_id = :f
UNION ALL SELECT 'camtrap_deployment_days', coalesce(sum(effort_days),0) FROM effort.v_camtrap_effort WHERE facility_id = :f
UNION ALL SELECT 'gps_fixes', count(*) FROM movement.gps_fix g
  JOIN movement.tag_deployment t ON t.tag_deployment_pk = g.tag_deployment_pk WHERE t.facility_id = :f
UNION ALL SELECT 'characteristic_versions', count(*) FROM facility.characteristics WHERE facility_id = :f
UNION ALL SELECT 'operations_events', count(*) FROM operations.schedule WHERE facility_id = :f
UNION ALL SELECT 'survey_effort_rows', count(*) FROM effort.survey_effort WHERE facility_id = :f
UNION ALL SELECT 'papers', count(*) FROM literature.paper_facility WHERE facility_id = :f
UNION ALL SELECT 'unvalidated_blobs', count(*) FROM lineage.unvalidated_blob WHERE :f = ANY(facility_ids);
```

`core.facility_dossier_detail(facility_id, domain)` returns the rows.

## How the schemas connect

Cross-schema links are by key, mostly `facility_id`, `site_id`,
`taxon_id` and `package_id`. They are not drawn in the per-schema
diagrams below:

```mermaid
erDiagram
  CATALOG_PACKAGE ||--o{ LINEAGE_LOAD_RUN : "package_id"
  LINEAGE_LOAD_RUN ||--o{ CAMTRAP_DEPLOYMENT : "load_id"
  CORE_FACILITY ||--o{ CORE_SITE : "facility_id"
  CORE_FACILITY ||--o{ CAMTRAP_DEPLOYMENT : "facility_id"
  CORE_FACILITY ||--o{ MOVEMENT_TAG_DEPLOYMENT : "facility_id"
  CORE_FACILITY ||--o{ FACILITY_CHARACTERISTICS : "facility_id"
  CORE_FACILITY ||--o{ OPERATIONS_SCHEDULE : "facility_id"
  CORE_FACILITY ||--o{ EFFORT_SURVEY_EFFORT : "facility_id"
  CORE_FACILITY ||--o{ LITERATURE_PAPER_FACILITY : "facility_id"
  CORE_SITE ||--o{ CAMTRAP_DEPLOYMENT : "site_id"
  CAMTRAP_DEPLOYMENT ||--o{ CAMTRAP_OBSERVATION : "deployment_pk"
  CORE_TAXON ||--o{ CAMTRAP_OBSERVATION : "taxon_id"
  MOVEMENT_TAG_DEPLOYMENT ||--o{ MOVEMENT_GPS_FIX : "tag_deployment_pk"
  CATALOG_PAPER ||--o{ LITERATURE_PAPER_FACILITY : "paper_id"
```

## Diagrams per schema

Generated by eralchemy2. Scroll inside a diagram when it is wider than the
page.

=== "core"

    <div class="erd" markdown>
    ![core schema ERD](../assets/erd/core.svg)
    </div>

=== "catalog"

    <div class="erd" markdown>
    ![catalog schema ERD](../assets/erd/catalog.svg)
    </div>

=== "camtrap"

    <div class="erd" markdown>
    ![camtrap schema ERD](../assets/erd/camtrap.svg)
    </div>

=== "movement"

    <div class="erd" markdown>
    ![movement schema ERD](../assets/erd/movement.svg)
    </div>

=== "facility"

    <div class="erd" markdown>
    ![facility schema ERD](../assets/erd/facility.svg)
    </div>

=== "operations"

    <div class="erd" markdown>
    ![operations schema ERD](../assets/erd/operations.svg)
    </div>

=== "effort"

    <div class="erd" markdown>
    ![effort schema ERD](../assets/erd/effort.svg)
    </div>

=== "literature"

    <div class="erd" markdown>
    ![literature schema ERD](../assets/erd/literature.svg)
    </div>

=== "lineage"

    <div class="erd" markdown>
    ![lineage schema ERD](../assets/erd/lineage.svg)
    </div>

=== "covariates"

    <div class="erd" markdown>
    ![covariates schema ERD](../assets/erd/covariates.svg)
    </div>

=== "sim"

    <div class="erd" markdown>
    ![sim schema ERD](../assets/erd/sim.svg)
    </div>
