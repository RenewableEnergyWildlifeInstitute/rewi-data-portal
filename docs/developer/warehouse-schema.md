# Warehouse schema

The REWI Wildlife Evidence Warehouse is the database `rewi_evidence`, with
one schema per domain. The architecture's
[cumulative database](../architecture.md#1-the-cumulative-database)
section explains why it is one database split into schemas, and
[Evidence Warehouse](../maintainer/warehouse.md#roles) describes its
roles. The DDL is plain
SQL in `ext/warehouse/sql/`, applied by the alembic revisions in
`ext/warehouse/alembic/versions/` when `ckan rewi-warehouse upgrade` runs
as `wh_owner`.

The per-schema diagrams are drawn from the live database by `docs/tools/erd.py`,
so they show the migrations as they are.
[Regenerate them](docs.md#regenerating-the-warehouse-erd) after every
migration.

## Conventions

| Topic | Convention |
|---|---|
| Lineage columns | Every row-level domain table has `package_id uuid NOT NULL`, `resource_id uuid`, `owner_org_id uuid`, `load_id bigint NOT NULL` and `src_row int`. `load_id` points at `lineage.load_run`. The loader replaces a package's slice of every target table in one transaction, keyed on `package_id`. |
| Keys | A surrogate `bigint` primary key, plus `UNIQUE (package_id, <source key>)`. Source identifiers, such as a Camtrap `deploymentID`, are unique only within one package. |
| Facilities | `facility_id` (`core.facility`) is the cross-domain join key. It is set on deployments and tag deployments, and `facility_match` records how it was found: `explicit`, `alias`, `spatial` or `none`. |
| Taxa | Names resolve to `core.taxon` against the GBIF backbone. An unresolved name keeps `taxon_id NULL` and its verbatim name. |
| Geometry | 4326 for points, and 5070 (CONUS Albers) for areas and distances. |
| Row security | Every domain fact table has `ENABLE` and `FORCE ROW LEVEL SECURITY`, with exactly three policies: `loader_all` for `wh_loader`, `analyst_read` for `SELECT` by `wh_analyst` and `wh_owner`, and `analyst_ext_read` for `SELECT` by outside analysts (`wh_analyst_ext`), limited to the contributed datasets in their grant's scope. `core.protect_fact_table('<schema>.<table>')` sets them up. |
| Grants | `wh_loader` has `SELECT`, `INSERT`, `UPDATE` and `DELETE` on every fact table, and `wh_analyst` has `SELECT`. |

## Schemas

| Schema | Tables | Notes |
|---|---|---|
| `catalog` | `package`, `organization`, `project`, `paper` | Metadata mirror of every CKAN dataset, including unvalidated and harvested ones, with no content ([R10](../requirements.md#r10 "Unvalidated data stay as files")). `package.study_id` is the study of the 5/3 rule. |
| `core` | `facility`, `facility_alias`, `site`, `taxon`, `taxon_match`, `us_state`, `us_county`, `bcr`, `ecoregion_l3`, the view `v_facility_public`, and the REWI tables `rewi_site`, `sampling_location`, `sampling_location_habitat`, `sampling_location_management`, `sampling_location_group`, `package_taxon` | Shared dimensions. `v_facility_public` shows non-confidential facilities and `geom_public` only. The REWI tables hold the sites, sampling locations and taxon lists of REWI packages (Observational now; Camera Trap and Passive Acoustic next), loaded by `warehouse/mappings/rewi_core.py`; they were `renewable_wildlife_obs.site`, `sampling_location*` and `taxon` until `wh0008_core_sampling_locations` moved them, keeping the data. Each sampling location's dimensions (`sampling_location_dimensions`) and facility, fencing and solar-array details are columns of `sampling_location`; its habitat classes, vegetation management periods and study-design groups have their own tables (a sampling location may be in several groups of one type); `sampling_location_management.management_methods` is text[]. `rewi_site` joins `sites` and `site_facilities`; `package_taxon` is each package's taxon list with its `core.taxon` match. `rewi_site.eia_plant_code` and the coordinates are protected fields: no web role reads these tables. |
| `camtrap` | `deployment`, `media`, `observation` | Camtrap DP 1.0.2 columns, plus `site_id`, `facility_id` and `facility_match`. Media files are never stored. |
| `movement` | `animal`, `tag`, `tag_deployment`, `gps_fix` | Movebank attribute names. `gps_fix` is partitioned by year (`gps_fix_2023`, ...) with a BRIN index. |
| `facility` | `characteristics`, in dated versions, and `infrastructure_unit` | The simulator's "Y" vocabulary. |
| `operations` | `schedule` | Curtailment, mowing, grazing and other operations, with an optional `rrule`. |
| `renewable_wildlife_obs` | `survey`, `survey_covariate`, `observation` | REWI Observational surveys at solar, wind and transmission sites (the schema was `solar_obs` until `wh0005_renewable_wildlife_obs` renamed it, keeping the data; its `sampling_location*` tables and columns were `location*` until `wh0006_sampling_locations`, after the standards' rename). Its sites, sampling locations and taxon list are in `core` (`rewi_site`, `sampling_location*`, `package_taxon`) since `wh0008_core_sampling_locations`; `survey.sampling_location_pk` and `observation.site_pk` and `sampling_location_pk` point there. `;`-separated standard fields (`observation.behavior`) are text[], and `survey_covariate.instrument` names the meter. Each `survey` stores its search effort as reported and as derived: minutes, observers, person-minutes, and area or length searched. `observation` holds survey observations and opportunistic sightings (`opportunistic`, no `survey_pk`). The coordinates are protected fields: no web role reads this schema. |
| `effort` | The views `v_camtrap_effort` (deployment-days), `v_movement_effort` (tag-days), `v_plot_effort` (survey person-minutes and area) and `v_all_effort` (all three) | Effort is derived from the data package it belongs to, never typed in. |
| `literature` | `paper_dataset`, `paper_project`, `paper_facility`, `paper_taxon` | Link tables, synced from CKAN papers. |
| `lineage` | `load_run`, `resource_version`, `unvalidated_blob`, `external_identifier`, `unresolved_facility` | Loads, archived inputs with sha256, unvalidated file hashes, crosswalk identifiers, the facility review queue. |
| `staging` | `r<load_id>_<role>` | Scratch tables for one load, dropped after it. |
| `covariates` | `definition`, `site_covariate`, `cache_index` | Written by `r-batch`. |
| `mart` | Materialized views, `SECURITY DEFINER` functions, `build_info` | The aggregates the portal's pages and the apps read. See [Insights marts](../maintainer/insights.md). |
| `sim` | `model_run`, `model_species`, `prediction_cache` | The simulator's models. |

`lineage.load_run` has `CHECK (package_type <> 'unvalidated')`. It is the
third of three guards that keep unvalidated data out of tables ([R10](../requirements.md#r10 "Unvalidated data stay as files")),
after `IXloader.can_upload` and `IDataValidation.can_validate`.

## The facility dossier query

`core.facility_dossier(facility_id uuid)` answers [R3](../requirements.md#r3 "A database for CKAN and a cumulative database"): it returns one count
per domain for a facility. Each count is an independent sub-select, so
there is no join fan-out:

```sql
SELECT 'camtrap_observations', count(*) FROM camtrap.observation o
  JOIN camtrap.deployment d ON d.deployment_pk = o.deployment_pk WHERE d.facility_id = :f
UNION ALL SELECT 'camtrap_deployment_days', coalesce(sum(effort_days),0) FROM effort.v_camtrap_effort WHERE facility_id = :f
UNION ALL SELECT 'gps_fixes', count(*) FROM movement.gps_fix g
  JOIN movement.tag_deployment t ON t.tag_deployment_pk = g.tag_deployment_pk WHERE t.facility_id = :f
UNION ALL SELECT 'characteristic_versions', count(*) FROM facility.characteristics WHERE facility_id = :f
UNION ALL SELECT 'operations_events', count(*) FROM operations.schedule WHERE facility_id = :f
UNION ALL SELECT 'plot_surveys', count(*) FROM renewable_wildlife_obs.survey WHERE facility_id = :f
UNION ALL SELECT 'plot_person_hours', round(coalesce(sum(person_minutes),0) / 60.0, 2) FROM effort.v_plot_effort WHERE facility_id = :f
UNION ALL SELECT 'plot_observations', count(*) FROM renewable_wildlife_obs.observation WHERE facility_id = :f
UNION ALL SELECT 'papers', count(*) FROM literature.paper_facility WHERE facility_id = :f
UNION ALL SELECT 'unvalidated_blobs', count(*) FROM lineage.unvalidated_blob WHERE :f = ANY(facility_ids);
```

`core.facility_dossier_detail(facility_id, domain)` returns the rows
themselves.

## How the schemas connect

Cross-schema links are by key, mostly `facility_id`, `site_id`,
`taxon_id` and `package_id`. The per-schema diagrams below do not draw
them, so the main ones are shown here:

```mermaid
erDiagram
  CATALOG_PACKAGE ||--o{ LINEAGE_LOAD_RUN : "package_id"
  LINEAGE_LOAD_RUN ||--o{ CAMTRAP_DEPLOYMENT : "load_id"
  CORE_FACILITY ||--o{ CORE_SITE : "facility_id"
  CORE_FACILITY ||--o{ CAMTRAP_DEPLOYMENT : "facility_id"
  CORE_FACILITY ||--o{ MOVEMENT_TAG_DEPLOYMENT : "facility_id"
  CORE_FACILITY ||--o{ FACILITY_CHARACTERISTICS : "facility_id"
  CORE_FACILITY ||--o{ OPERATIONS_SCHEDULE : "facility_id"
  CORE_FACILITY ||--o{ SAMPLING_LOCATION : "facility_id"
  CORE_FACILITY ||--o{ PLOT_SURVEY : "facility_id"
  CORE_FACILITY ||--o{ LITERATURE_PAPER_FACILITY : "facility_id"
  CORE_SITE ||--o{ CAMTRAP_DEPLOYMENT : "site_id"
  CORE_SITE ||--o{ SAMPLING_LOCATION : "core_site_id"
  SAMPLING_LOCATION ||--o{ PLOT_SURVEY : "sampling_location_pk"
  PLOT_SURVEY ||--o{ PLOT_OBSERVATION : "survey_pk"
  CORE_TAXON ||--o{ PLOT_OBSERVATION : "taxon_id"
  CAMTRAP_DEPLOYMENT ||--o{ CAMTRAP_OBSERVATION : "deployment_pk"
  CORE_TAXON ||--o{ CAMTRAP_OBSERVATION : "taxon_id"
  MOVEMENT_TAG_DEPLOYMENT ||--o{ MOVEMENT_GPS_FIX : "tag_deployment_pk"
  CATALOG_PAPER ||--o{ LITERATURE_PAPER_FACILITY : "paper_id"
```

## Schema diagrams

eralchemy2 draws one diagram per schema, except `staging`, and `effort`
and `mart`, which hold only views.
Scroll inside a diagram when it is wider than the page.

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

=== "renewable_wildlife_obs"

    <div class="erd" markdown>
    ![renewable_wildlife_obs schema ERD](../assets/erd/renewable_wildlife_obs.svg)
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
