# REWI Unified Wildlife Data Portal: Architecture

Status: authoritative design, 2026-10-14; last revised 2026-12-15. Scope: the client's requirements [R1](requirements.md#r1 "Three ways to share data") to [R32](requirements.md#r32 "Frictionless data packages, not Trapper") only, listed with how each is met in [Requirements](requirements.md). Each "R" number in this document links to its requirement. Trapper is not deployed, per [R32](requirements.md#r32 "Frictionless data packages, not Trapper").

This document combines three candidate designs (ckan-native, warehouse-first and ops-cost) after three judge reviews. It starts from the highest-scoring overall (ckan-native, 246/300; ops-cost 245; warehouse-first 228). It fixes every factual error and requirement gap the judges raised and takes the best ideas from the other two. Section 17 lists what changed and why.

The parallel build is defined in [`docs/build-plan.json`](build-plan.json). Every component spec there points back to sections of this document.

Conventions:
- *(verify)* marks something that has to be confirmed in a test container before anyone relies on it.
- Paths are relative to the monorepo root `/home/awilk/dev/rewi-data-portal`.

---

## 0. Baseline and guiding decisions

1. **CKAN 2.11.6 on Python 3.10** (`ckan/ckan-base:2.11.6-py3.10`). Move to 2.12 only when two things are true: upstream ckanext-validation has merged PR #121 (the qld-gov-au fork), and the stack passes on Python 3.14. The checklist is in §16.
2. **We extend existing code, not fork it.** All new CKAN plugins go into the existing distribution `ckan/extensions/ckanext-rewi_schemas`, alongside the existing `rewi_schemas` plugin, so its git history and entry point are kept. The existing `_apply_template` contract still holds (§3.5):
   - an absent key leaves `schema` untouched;
   - an empty key sets `schema` to `''`;
   - an unknown key raises `ValidationError`;
   - the path-traversal guard stays.
3. **apps/spatcovext becomes the R package `rewicov`.** The existing Shiny app keeps working. The [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") simulation app is built on top of it.
4. **Everything runs on one VM with one compose project**, using pinned images and sized for under $10k/yr including maintenance (§13).
5. **New package types and apps are added through registries and data folders**, never by editing core code ([R8](requirements.md#r8 "New package types, and data that is not a package"), [R13](requirements.md#r13 "More package types later"), [R29](requirements.md#r29 "Room for new visualizations and apps")).
6. **CKAN is the system of record.** The Evidence Warehouse is derived from it and can always be rebuilt from archived inputs.

---

## 1. The "[cumulative database]"

*Requirements:* [R3](requirements.md#r3 "A database for CKAN and a cumulative database") (a database for CKAN and a cumulative database); [R4](requirements.md#r4 "Name the cumulative database") (name the cumulative database).

### 1.1 Name

It is called the **REWI Wildlife Evidence Warehouse** ("the Warehouse"). The PostgreSQL database is `rewi_evidence`.

- **Wildlife evidence:** it holds camera-trap observations, movement tracks, plot surveys and their search effort, facility characteristics, operations schedules and papers. All of these are evidence about how wildlife and renewable energy interact. "Observations" alone would be too narrow.
- **Warehouse:** it is a conformed, typed, read-optimised store, loaded only from validated packages whose owners contribute them (§6.7). Data is never authored in it. CKAN plus the archived input files are the system of record, and `ckan rewi-warehouse rebuild` recreates the Warehouse from them.

### 1.2 Decision: one PostgreSQL/PostGIS cluster, three databases, and one Warehouse database split into domain schemas

| Option | Verdict | Reasoning |
|---|---|---|
| Everything in the CKAN database | Rejected | [R3](requirements.md#r3 "A database for CKAN and a cumulative database") asks for CKAN to have its own database. CKAN's alembic migrations own that database, so mixing in analytic tables puts `ckan db upgrade` at risk and enlarges the impact of any failure. |
| Use the CKAN datastore as the Warehouse | Rejected | The datastore makes one UUID-named table per resource, with types inferred by xloader. It has no harmonisation, no cross-package foreign keys, and permissions that follow `resource_show`. It stays as the preview and per-resource API store only. |
| One database per domain (camtrap DB, movement DB, …) | Rejected | [R3](requirements.md#r3 "A database for CKAN and a cumulative database")'s central query is "everything for facility X", which joins every domain. Postgres cannot join across databases without `postgres_fdw` or dblink, which are fragile, plan poorly, and multiply backups and role sets. |
| **One cluster with databases `ckan`, `datastore` and `rewi_evidence`, where `rewi_evidence` has one schema per domain** | **Chosen** | Cross-domain joins are plain SQL. Schemas give per-domain grants, migrations and `pg_dump -n`. One instance means one memory budget and one backup job ([R30](requirements.md#r30 "Hosting under $10,000 a year")). |

- **Image:** `postgis/postgis:17-3.5`. CKAN 2.11 on PostgreSQL 17 is *(verify)*: ckan-docker defaults to PG16. If PG17 fails CKAN's test suite, use `postgis/postgis:16-3.5`; nothing else in this design changes.
- **Splitting later:** if the Warehouse grows past about 200 GB or starts competing with CKAN for CPU, move `rewi_evidence` to its own cluster with a dump/restore. The application only sees the config keys `rewi.warehouse.*_url`.

### 1.3 Schemas inside `rewi_evidence`

Every row-level domain table carries the same lineage columns: `package_id uuid NOT NULL`, `resource_id uuid`, `owner_org_id uuid`, `load_id bigint NOT NULL` and `src_row int`. Each table uses a surrogate `bigint` primary key plus `UNIQUE (package_id, <source key>)`, because, for example, a Camtrap `deploymentID` is only unique within one package.

| Schema | Tables | Notes |
|---|---|---|
| `catalog` | `package` (id, name, type, owner_org_id, access_tier, allow_aggregate_use, embargo_until, location_precision, research_project_id, study_id, package_type, state_fips[], spatial_public geometry, temporal_start/end, metadata_modified), `organization`, `project`, `paper` | A mirror of CKAN metadata for **every** dataset, including unvalidated and harvested ones. It holds metadata only; no content ([R10](requirements.md#r10 "Unvalidated data stay as files")). Written by the `rewi_warehouse` IPackageController hooks. Views `v_loadable_package` (contributed, not under embargo, valid: may be promoted) and `v_warehouse_package` (contributed, not under embargo, with a current load: what the marts count), with the functions `catalog.loadable` and `catalog.is_embargoed` (§6.7). |
| `core` | `facility` (facility_id uuid, facility_code UNIQUE e.g. `SOL-TX-0042`, name, technology `solar_pv`/`wind_onshore`/`wind_offshore`/`storage`/`transmission`/`reference_site`/`other`, capacity_mw, status, commercial_operation_date, `geom MultiPolygon 5070`, `centroid Point 4326`, `location_confidential bool`, `geom_public Point 4326` (county centroid when confidential), state_fips, county_fips, bcr, eco_l3, uswtdb_ids int[], uspvdb_id), `facility_alias` (facility_id, alias, source_package_id), `site` (site_id, facility_id NULL, site_role inside/edge/control/reference, geom Point 4326), `taxon` (taxon_id, scientific_name, rank, gbif_key, itis_tsn, vernacular_en, class, order, family), the REWI tables every REWI type shares (moved from `renewable_wildlife_obs` by `wh0008_core_sampling_locations`): `rewi_site` (REWI sites with their `site_facilities` row: eia_plant_code, phase, capacity; was `renewable_wildlife_obs.site`), `sampling_location` (plots, transects, points, with their `sampling_location_dimensions` row: design length/width/radius/area, their `sampling_location_facilities` and `sampling_location_solar_arrays` rows and fencing (`fence_type`, `fence_height_m`, `fence_gaps`, `fence_gap_width_m`, `fence_gap_height_m`, `fence_gap_comments`); `core_site_id`), `sampling_location_habitat` (habitat class, rank, cover), `sampling_location_management` (management periods: `management_methods` text[], `mowings_per_year`, seed mix), `sampling_location_group` (block, pair, cluster), `package_taxon` (the package's taxon list, `incidental`, with its `taxon_id`; was `renewable_wildlife_obs.taxon`), `us_state`, `us_county` (Census cartographic boundaries 1:500k, 4326 and 5070), `bcr`, `ecoregion_l3` | `facility_id` is the cross-domain join key. The REWI tables are loaded by `warehouse/mappings/rewi_core.py` for each REWI package, with `facility_id` and `facility_match` on `rewi_site` and `sampling_location` (facilities resolved per sampling location, §1.6); `eia_plant_code` and the coordinates are protected fields: they are granted to the loader and analysts only, and the dossier leaves `rewi_site` out. Taxa resolve against the GBIF backbone at load time. Names that cannot be resolved keep `taxon_id NULL` and their verbatim name. |
| `camtrap` | `deployment`, `media`, `observation` | Camtrap DP 1.0.2 columns, plus `site_id`, `facility_id` and `facility_match` (`explicit`/`alias`/`spatial`/`none`) **at deployment level**. Media files themselves are never stored; `file_path` keeps the uploader's URL. Index on `(taxon_id, event_start)`, BRIN index on `event_start`. |
| `movement` | `animal`, `tag`, `tag_deployment` (facility_id, facility_match), `gps_fix` (`geom Point 4326`, `event_time`; `PARTITION BY RANGE (event_time)` with one partition per year, BRIN index) | Column names follow the Movebank Attribute Dictionary, as INBO movepub does. |
| `facility` | `characteristics` (SCD-2, i.e. dated versions: facility_id, valid_from, valid_to; solar fields panel_mount, panel_height_min_m, row_spacing_m, ground_cover_ratio, fence_type, fence_height_m, wildlife_permeable_fence, vegetation_cover, total_area_ha, lighting; wind fields turbine_count, hub_height_m, rotor_diameter_m), `infrastructure_unit` (turbine or array block, with geometry) | These are the [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") "Y" inputs. |
| `operations` | `schedule` (facility_id, unit_id NULL, activity_type curtailment/mowing/grazing/herbicide/construction/maintenance/lighting/operation, start_ts, end_ts, rrule NULL, parameters jsonb) | |
| `renewable_wildlife_obs` (named `solar_obs` until `wh0005_renewable_wildlife_obs`; its `sampling_location*` tables and columns were `location*` until `wh0006_sampling_locations`; its sites, sampling locations and taxa moved to `core` in `wh0008_core_sampling_locations`) | `survey` (reported and derived search effort: search_minutes, observers, person_minutes, area_searched_m2, length_searched_m), `survey_covariate` (with the meter's `instrument`), `observation` (survey observations and opportunistic sightings, flag `opportunistic`, `survey_pk` NULL for sightings; `behavior` text[]); `facility_id` and `facility_match` on survey and observation; `survey.sampling_location_pk`, `observation.site_pk` and `observation.sampling_location_pk` reference `core.sampling_location` and `core.rewi_site` | REWI Solar Observational 1.0.0 (`rewi_observational_1_0_0`). Surveys and observations take their sampling location's facility (§1.6). The coordinates are protected fields: the schema is granted to the loader and analysts only. |
| `effort` | Views only: `v_camtrap_effort` (deployment-days), `v_movement_effort` (tag-days of finished tag deployments), `v_plot_effort` (person-minutes and area or length searched per REWI Observational survey, aborted surveys excluded), `v_all_effort` (method, unit, value per row of all three) | Effort is derived from the data package it belongs to, never typed in by hand. `effort.survey_effort` and its hand-typed type `rewi_effort_v1` were removed on 2026-12-08 (`wh0003_plot_surveys`). |
| `literature` | `paper_dataset`, `paper_project`, `paper_facility`, `paper_taxon` | Synced from the CKAN `paper` type (§7). `catalog.paper` holds the paper rows themselves. |
| `lineage` | `load_run` (load_id, package_id, package_type, type_version, mapping_version, fingerprint, status running/succeeded/failed/superseded/retracted/withdrawn/refused, started_at, finished_at, row_counts jsonb, warnings jsonb, triggered_by, ckan_activity_id), `resource_version` (resource_id, load_id, sha256, size, last_modified, validation_status, schema_key, archive_uri), `unvalidated_blob` (resource_id, package_id, sha256, mimetype, size, facility_ids uuid[], registered_at), `external_identifier` (package_id, scheme doi/dct_identifier/harvest_guid/movebank_study_id, value), `unresolved_facility` (package_id, resource_id, value, suggested_facility_id, status) | `unvalidated_blob` records the **hash and metadata** of unvalidated files so the facility dossier can list them. Their contents are never parsed ([R10](requirements.md#r10 "Unvalidated data stay as files")). |
| `staging` | `r<load_id>_<role>` | Per-load scratch tables, dropped after each load. |
| `covariates` | `definition` (loaded from spatcovext `data/example/predictor_definitions.csv`), `site_covariate` (site_id or facility_id, buffer_m, covariate, value, source, source_year), `cache_index` (geometry hash, scale, dataset, year, path) | Filled by the R batch job (§10.6). |
| `mart` | Materialized views and SECURITY DEFINER functions (§10.2) | The only schema CKAN web and the apps read. |
| `sim` | `model_run`, `model_species`, `prediction_cache` | For the [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") simulation (§10.6). |

### 1.4 Database roles and row security

Roles are created by `deploy/postgres/initdb/30_evidence.sql`.

| Role | Rights | Used by |
|---|---|---|
| `wh_owner` | Owns all DDL | alembic (`ckan rewi-warehouse upgrade`) |
| `wh_loader` | DML on `catalog`, `core`, domain schemas, `lineage`, `staging`, `covariates` | `ckan-worker-evidence` |
| `wh_mart` | SELECT on `mart.*` except `mart.sim_training_set`, and the view `core.v_facility_public` (non-confidential facilities, `geom_public` only); EXECUTE on `mart.org_*` SECURITY DEFINER functions | CKAN web (insights, org dashboard, coverage, facility autocomplete) |
| `wh_dossier` | EXECUTE only on the SECURITY DEFINER functions `core.facility_dossier` and `core.facility_dossier_detail` | CKAN web, for the sysadmin-only dossier page |
| `wh_app` | SELECT on `mart.*` except `mart.sim_training_set`, plus `sim.*`, `covariates.*`, `core.us_state`, `core.us_county`, `core.bcr`, `core.ecoregion_l3` | Shiny apps. **No access to fact tables.** |
| `wh_trainer` | SELECT on `mart.sim_training_set` and `covariates.*`; INSERT/UPDATE on `sim.*` and `covariates.*` | `r-batch` model fitting and covariate refresh |
| `wh_analyst` | SELECT on every schema | [R3](requirements.md#r3 "A database for CKAN and a cumulative database")'s "superuser query". Named logins (`wha_<name>`) through an SSH tunnel with psql or DBeaver. Never exposed to the web. The fact tables hold contributed data only (§6.7), so analysts see nothing else. Logins are for REWI staff and for outside analysts REWI approves through a Warehouse access request (§6.7); outside analysts' logins expire. |
| `wh_analyst_ext` | NOLOGIN. SELECT on the fact tables (domain schemas, `core.facility`), `effort`, the reference tables of `core`, `literature` (papers' dataset links only through `literature.v_ext_paper_dataset`), the aggregate marts `wh_app` reads, and the views `catalog.v_ext_package`, `v_ext_organization`, `v_ext_citation` and `v_ext_paper`; rows only of the packages in the login's grant scope (policy `analyst_ext_read`). No `lineage`, `staging`, `sim`, `covariates`, raw `catalog` tables, row-level marts or dossier functions (client decisions 2026-12-14 and 2026-12-15) | Outside analysts approved through a Warehouse access request (§6.7): expiring `wha_<name>` logins, members of this role only. `wh_analyst` is a member, so REWI staff keep everything. |
| `wh_gatekeeper` | NOLOGIN, CREATEROLE, ADMIN on `wh_analyst_ext` (without its privileges), `pg_signal_backend`; owns the SECURITY DEFINER functions `gatekeeper.wha_create`, `wha_set_password`, `wha_drop`, `wha_list` (`deploy/postgres/initdb/lib/gatekeeper.psql`) and writes `catalog.ext_grant_scope` | Nobody logs in as it |
| `wh_provisioner` | LOGIN; EXECUTE on the four gatekeeper functions only (`search_path=pg_catalog`). The functions accept only `wha_[a-z][a-z0-9_]{0,39}` names (quoted with `%I`), SCRAM-SHA-256 verifiers, an expiry within 400 days, and drop only logins whose sole membership is `wh_analyst_ext` | `ckan-worker-evidence` and `ckan-cron` (`CKAN_REWI_WH_PROVISIONER_URL`), never CKAN web |

- **Defence in depth.** Every domain fact table has `ENABLE` + `FORCE ROW LEVEL SECURITY` with exactly three policies: `loader_all` (TO `wh_loader`, USING true), `analyst_read` (TO `wh_analyst`, FOR SELECT, USING true) and `analyst_ext_read` (TO `wh_analyst_ext`, FOR SELECT, USING `package_id = ANY (catalog.ext_package_ids())`; `core.facility` also shows reference facilities without a package). A role granted a fact table by mistake therefore sees zero rows. `core.protect_fact_table` and `core.ensure_gps_partition` apply the same policies to new tables and GPS partitions (wh0007).
- **Outside analysts' scope.** `catalog.ext_package_ids()` (SECURITY DEFINER) reads the session login's row of `catalog.ext_grant_scope` (written only by `wh_gatekeeper`; none, or expired, means no rows) and returns `catalog.ext_package_ids_for(scope)`: datasets that are contributed, not under embargo and currently loaded, filtered by the grant's package types, organizations, states, species (`catalog.package.taxa`, so at dataset level) and years. `catalog.package` itself has row security (not forced) with the same three policies, and `wh_analyst_ext` reads only its `id` and `research_project_id` columns (for the effort views). The catalog views show Private datasets and datasets of hidden organizations as a stable id and "Withheld".
- **Apps never read rows.** Apps only read aggregates and the outputs of models that were trained on contributed data. This replaces two earlier ideas: ckan-native's `access_tier IN ('public','meta_only')` app policy, which leaked Restricted Access data, and warehouse-first's per-user `can_read()` RLS, which trusted identity headers and carried a per-row function cost.

### 1.5 The canonical facility query

*Requirements:* [R3](requirements.md#r3 "A database for CKAN and a cumulative database") (a database for CKAN and a cumulative database).

The query is shipped as `core.facility_dossier(facility_id uuid)`. Each count runs as an independent sub-select, so there is no join fan-out. Links are made at deployment and tag-deployment level, not dataset level.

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

A companion function, `core.facility_dossier_detail(facility_id, domain)`, returns the rows themselves. A sysadmin-only page, `/ckan-admin/warehouse/facility/<facility_code>`, shows the dossier. It connects as `wh_dossier` (`rewi.warehouse.dossier_url`), which can only call these two functions, with `statement_timeout = 30s`. Web processes never hold `wh_analyst` credentials.

### 1.6 Facility resolution

The loader tries each method in order and records which one matched in `facility_match`:

1. **explicit:** a manifest-declared field, e.g. Camtrap `deploymentGroups` matching `facility:<code>`.
2. **alias:** the dataset field `rewi_facilities`, or the value looked up in `core.facility_alias`.
3. **spatial:** the deployment point lies within the manifest's `spatial_match_m` (default 2000 m) of a facility geometry.
4. **none:** the value is written to `lineage.unresolved_facility` and appears on the org dashboard for review.

`core.facility` is seeded from the public USGS USWTDB and USPVDB databases (check their licences before seeding) and from `rewi_facility_v1` packages.

**EIA plant codes.** A facility's EIA plant code is stored as the alias `EIA-<code>`, for example `EIA-65511`. Seeding writes it from the USGS rows, and a `rewi_facility_v1` package writes it from its optional `eia_plant_code` column (an integer from 1 to 999999, as `eiaPlantCode` in the REWI standards). The rules are:

- **Reference form.** A reference names a facility by EIA plant code as `EIA-<code>`, wherever a facility code is accepted: `facility:EIA-65511` in a manifest's explicit field, or `EIA-65511` in the dataset field `rewi_facilities`. It resolves at the alias step, so `facility_match` is `alias`. A bare number is not read as an EIA plant code, because digits alone are also a valid facility code and a common site or plot ID.
- **One facility per code.** If a package's `eia_plant_code` is already the alias of a different facility (a seeded one, another package's, or another row of the same package), the load fails. The error names both facility codes, and the previous load stays current. Registering the plant under the seeded facility's own code is not a conflict: the package takes that facility over, alias included. An alias that seeding gave to two facilities (a wind and solar hybrid, or a plant across a state line) is ambiguous and resolves to neither.

**REWI Observational surveys.** `rewi_observational_1_0_0` (`warehouse/mappings/rewi_observational.py`, with the shared REWI part in `warehouse/mappings/rewi_core.py`) resolves facilities per sampling location. The reference of a sampling location is its site's `EIA-<eiaPlantCode>` (`site_facilities` has one row per `siteID`), built by the mapping because a manifest `explicit` pattern cannot add the prefix. It resolves at the alias step, so every sampling location of a site with a known plant gets that facility, with `facility_match = alias`. A sampling location whose site has no code, or a code that names no facility, falls back to the dataset's `rewi_facilities`, then to its point (manifest `facility_resolution.spatial` on `sampling_locations`), then to the review queue, labelled `EIA-<code>` or with the sampling location and its point. A site takes the facility most of its sampling locations resolved to; surveys and survey observations take their sampling location's, and an opportunistic sighting its sampling location's, else its site's. The mapping never creates facilities or aliases from `site_facilities`, because only facility packages and seeding register them. `eiaPlantCode` is `rewi:sensitive`: it is kept in `core.rewi_site.eia_plant_code`, which no web role reads, and the alias is not shown on public pages or in `v_facility_public`.

---

## 2. Component diagram

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

Background work:

```mermaid
--8<-- "docs/diagrams/component-jobs.mmd"
```

Warehouse database roles by service (§1.4):

```mermaid
--8<-- "docs/diagrams/warehouse-roles.mmd"
```

---

## 3. Containers

*Requirements:* [R6](requirements.md#r6 "Deployable with Docker") (deployable with Docker).

The compose project lives in `deploy/`, adapted from `ckan/ckan-docker` master. That project has no tags; it was last checked at its 2026-05-07 commit.

Changes from ckan-docker:
- **Removed:** datapusher; nginx with its self-signed certificate (replaced by Caddy).
- **Added:** PostGIS, workers, cron, harvest consumers, R apps, backup.

**supervisord is not in `ckan/ckan-base:2.11`**, so each long-running process gets its own container. Every container from `ckan-worker` through `harvest-fetch` reuses the one CKAN image, which costs nothing extra on disk.

| Service | Image (pin) | Command / role | Memory limit |
|---|---|---|---|
| `proxy` | `caddy:2.10-alpine` *(verify the patch tag; pin by digest via Renovate)* | Automatic Let's Encrypt TLS, HSTS. Routes `/` to ckan:5000, `/apps/<slug>/*` to each app (`forward_auth ckan:5000 { uri /rewi/app-auth/<slug>; copy_headers X-Rewi-User-Id X-Rewi-User-Name X-Rewi-Sysadmin }`) and `/docs/*` to static files. Strips client-sent `X-Rewi-*` headers (`request_header -X-Rewi-*`). | 64 MB |
| `ckan` | `rewi/ckan:<git-sha>`, `FROM ckan/ckan-base:2.11.6-py3.10` | uwsgi web | 1.5 GB |
| `ckan-worker` | same | `ckan jobs worker default`: async resource validation, xloader, mail | 1 GB |
| `ckan-worker-evidence` | same | `ckan jobs worker evidence`: package validation, promotion, mirror sync, mart refresh | 1.5 GB |
| `ckan-cron` | same image plus `supercronic` v0.2.x (binary pinned by sha256 in the Dockerfile *(verify version)*) | Runs `deploy/cron/crontab` (§12.3) | 256 MB |
| `harvest-gather` | same | `ckan harvester gather-consumer` | 256 MB |
| `harvest-fetch` | same | `ckan harvester fetch-consumer` | 512 MB |
| `solr` | `ckan/ckan-solr:2.11-solr9-spatial` | Search with a BBOX field for ckanext-spatial. Heap 1 GB (`SOLR_JAVA_MEM=-Xms512m -Xmx1g`). | 1.5 GB |
| `redis` | `redis:7.4.11` | Job queue and harvest queue (`ckan.harvest.mq.type = redis`) | 256 MB |
| `db` | `postgis/postgis:17-3.5` *(PG17 compatibility: verify)* | `ckan`, `datastore`, `rewi_evidence`; initdb scripts in `deploy/postgres/initdb/`. `shared_buffers=1GB`. No published port. | 4 GB |
| `app-solar-sim` | `rewi/solar-camtrap-sim:<git-sha>` FROM `rewi/r-geo:4.3.3` | `R -e 'shiny::runApp("/app", host="0.0.0.0", port=3838)'`. **Plain `runApp`, not Shiny Server OSS**, which does not pass request headers to the session. | 2 GB |
| `app-spatcovext` | `rewi/spatcovext:<git-sha>` FROM `rewi/r-geo:4.3.3` | The existing covariate tool, for logged-in users. Compose profile `apps-extra`, off by default. | 2 GB |
| `r-batch` | `rewi/r-geo:4.3.3` + `apps/jobs/` | Transient: started with `docker compose run --rm r-batch Rscript jobs/<job>.R` from host systemd timers | 4 GB while running |
| `backup` | `rewi/backup` (`postgres:17-alpine` + restic *(verify the apk version)*) | Transient: nightly from a host systemd timer | 256 MB |

**Base image `rewi/r-geo:4.3.3`** (`apps/r-geo/Dockerfile`):
- `FROM rocker/r-ver:4.3.3`
- apt: `libgdal-dev libgeos-dev libproj-dev libudunits2-dev libmagick++-dev libcurl4-openssl-dev libssl-dev libxml2-dev libfontconfig1-dev`
- `renv::restore()` against Posit Package Manager jammy binaries.
- Expected size about 2 GB. The 4–5 GB `rocker/geospatial` image is avoided.

**Networks:**

| Network | Members |
|---|---|
| `web` | proxy, ckan, the apps |
| `ckan` | ckan, workers, cron, harvest, solr, redis |
| `db` | ckan, workers, cron, the apps, r-batch, backup, db |

Only `proxy` publishes ports, 80 and 443.

**Volumes:**
- `pg_data`
- `solr_data`
- `ckan_storage`: the filestore under `resources/` and `evidence_archive/`
- `r_cache`: the rewicov disk cache
- `models`
- `caddy_data`

**CKAN Python pins** (`ckan/requirements-ext.txt`):

```
ckanext-scheming @ git+https://github.com/ckan/ckanext-scheming@8d303d5040d4
ckanext-validation @ git+https://github.com/qld-gov-au/ckanext-validation@ea14c1cbab50   # pins frictionless==5.18.0 + tableschema
ckanext-dcat==2.4.4
ckanext-harvest==1.6.3
ckanext-xloader==2.6.0
ckanext-spatial==2.3.2
psycopg2-binary, GeoAlchemy2, shapely, PyYAML, jsonschema   # exact versions pinned in the lock file at build time
-e /srv/app/src_extensions/ckanext-rewi_schemas
```

Package-level validation uses the **same** `frictionless==5.18.0` that the fork pins. There is one environment, so there is no conflict.

**Plugin order.** For `IConfigurer` and templates, the plugin listed **first** wins. `rewi_schemas` must come before `validation`.

```
ckan.plugins = rewi_theme rewi_access rewi_research rewi_insights rewi_apps rewi_dcat
               rewi_warehouse rewi_schemas
               scheming_datasets validation activity comments datastore xloader datatables_view
               harvest dcat dcat_rdf_harvester dcat_json_harvester structured_data
               spatial_metadata spatial_query tracking image_view text_view
```

**Config written into `ckan.ini`.** The image entrypoint runs `ckan config-tool` over the fragments in `ckan/config/ckan.ini.d/*.ini`, in lexical order. Scheming keys must never be passed as envvars, because scheming reads them before ckanext-envvars runs and then silently falls back to the stock form:

```
scheming.dataset_schemas = ckanext.rewi_schemas:schemas/rewi_dataset.json
                           ckanext.rewi_schemas:schemas/rewi_project.json
                           ckanext.rewi_schemas:schemas/rewi_paper.json
scheming.presets = ckanext.scheming:presets.json ckanext.validation:presets.json
                   ckanext.rewi_schemas:schemas/rewi_presets.json
```

`scheming.group_schemas` is **not** set. Research projects are a dataset type (§7), and `research_project_group.json` is retired (§7.5).

---

## 4. Data-package-type plugin contract

*Requirements:* [R8](requirements.md#r8 "New package types, and data that is not a package") (new package types, and data that is not a package); [R9](requirements.md#r9 "Warn that non-package data are unvalidated") (warn that non-package data are unvalidated); [R10](requirements.md#r10 "Unvalidated data stay as files") (unvalidated data stay as files); [R13](requirements.md#r13 "More package types later") (more package types later); [R32](requirements.md#r32 "Frictionless data packages, not Trapper") (frictionless data packages, not Trapper).

### 4.1 Concepts

| Term | Meaning |
|---|---|
| **Package type** | A Frictionless Data Package profile, plus one Table Schema per **resource role**, plus an optional Warehouse mapping. Keys are identifier-safe: `camtrap_dp_1_0_2`. |
| `rewi_package_type` (dataset field) | The type the uploader chose ([R32](requirements.md#r32 "Frictionless data packages, not Trapper")). The reserved value `unvalidated` means "not a data package" ([R8](requirements.md#r8 "New package types, and data that is not a package"), [R9](requirements.md#r9 "Warn that non-package data are unvalidated")). |
| `rewi_resource_role` (resource field) | The resource's role within the type, e.g. `deployments`. The reserved role `supplementary` means a blob that is never validated or loaded (e.g. protocols, PDFs). |
| `validation_template` (existing resource field) | Now holds `"<type_key>/<role>"`. The original flat stems (`site_metadata_v1`, `water_quality_sample_v1`) and their compatibility type `legacy_table_v1` were removed on 2026-12-08: the portal is a prototype with no older data to keep. |

### 4.2 Registration

Two sources feed one registry, `ckanext.rewi_schemas.registry.REGISTRY`. It is loaded once at startup and refreshed by `ckan rewi-types reload` or a restart.

1. **Declarative (normal path).** A directory containing `package_type.yaml`, found under:
   - built-in `ckanext/rewi_schemas/package_types/`;
   - any path in `rewi.package_types.extra_paths` (space-separated);
   - any path returned by a plugin implementing `IRewiPackageType.rewi_package_type_paths()`, so a pip-installable `ckanext-rewi_pt_<x>` can ship types.
2. **Code hooks**, for types that need logic beyond the declarative mapping:

```python
# ckanext/rewi_schemas/interfaces.py
class IRewiPackageType(plugins.Interface):
    def rewi_package_type_paths(self) -> list[str]: ...           # dirs containing package_type.yaml
    def rewi_package_checks(self) -> dict[str, Callable]: ...     # name -> frictionless Check factory

class IRewiPackageValidation(plugins.Interface):
    def after_package_validation(self, package_id: str, status: str,
                                 fingerprint: str, report: dict) -> None: ...
```

At startup each manifest is validated:
- against `ckanext/rewi_schemas/package_types/manifest.schema.json`;
- every Table Schema against frictionless;
- `example/` with `frictionless validate`, in CI only.

An invalid type is logged and skipped. It never brings CKAN down.

Built-in package checks: `foreign_keys`, `profile`, `unique_keys` (Table Schema `uniqueKeys`, which frictionless 5.18 does not enforce) and `exclusive_minimum` (the field property `rewi:exclusiveMinimum`, since 5.18 has no native constraint). The last two come from the REWI portal standards (`packages/standard_checks.py`). For a `datapackage-v2` type, the profile check names the profile in `$schema` rather than `profile`.

### 4.3 Directory layout and manifest

```
package_types/camtrap_dp_1_0_2/
  package_type.yaml
  profile/camtrap-dp-profile.json          # vendored from tdwg/camtrap-dp@1.0.2, sha256 recorded in manifest
  schemas/deployments.json media.json observations.json
  example/datapackage.json *.csv           # CI fixture + docs
  README.md                                # rendered at /package-types/<key> and in the docs
```

```yaml
key: camtrap_dp_1_0_2
title: "Camera trap data package (Camtrap DP 1.0.2)"
version: "1.0.2"
spec: datapackage-v1
conforms_to: https://raw.githubusercontent.com/tdwg/camtrap-dp/1.0.2/camtrap-dp-profile.json   # -> dct:conformsTo
profile: {path: profile/camtrap-dp-profile.json, sha256: "<hash>"}
resources:
  deployments:  {schema: schemas/deployments.json,  required: true, formats: [csv]}
  media:        {schema: schemas/media.json,        required: true, formats: [csv]}
  observations: {schema: schemas/observations.json, required: true, formats: [csv]}
supplementary_allowed: true
package_checks: [foreign_keys, profile]
warehouse:                                # omit or null => validated but not warehoused
  mapping: ckanext.rewi_schemas.warehouse.mappings.camtrap_dp:load
  targets: {deployments: camtrap.deployment, media: camtrap.media, observations: camtrap.observation}
facility_resolution:
  explicit: {resource: deployments, field: deploymentGroups, pattern: "facility:(?P<code>[A-Z0-9-]+)"}
  spatial_match_m: 2000
taxon_field: {resource: observations, field: scientificName}
spatial_extent: {resource: deployments, lat: latitude, lon: longitude}
temporal_extent: {resource: deployments, start: deploymentStart, end: deploymentEnd}
derive:                                   # dataset fields filled from the data (4.7)
  rewi_facilities: {resource: deployments, field: deploymentGroups, pattern: "facility:(?P<code>[A-Z0-9-]+)"}
stats:                                    # lets a type feed marts without code (R13, R29)
  coverage_points: camtrap.deployment
  effort: effort.v_camtrap_effort
  taxa: camtrap.observation
sync_validation_max_bytes: 10485760       # smaller files validate synchronously (R11)
```

### 4.4 Types shipped in v1

| Key | Contents | Warehouse targets |
|---|---|---|
| `camtrap_dp_1_0_2` | TDWG Camtrap DP 1.0.2 | `camtrap.*`, `effort.v_camtrap_effort` |
| `rewi_movement_v1` | `reference-data`, `gps` (Movebank attribute names) | `movement.*`, `effort.v_movement_effort` |
| `rewi_facility_v1` | `facilities`, `characteristics`, `infrastructure`. `listed: false`: curated reference data, offered only to sysadmins | `core.facility`, `core.facility_alias`, `facility.*` |
| `rewi_operations_v1` | `schedule` | `operations.schedule` |
| `rewi_observational_1_0_0` | REWI Observational 1.0.0 (REWI Solar Observational until 2026-12-14) from the REWI portal standards (Data Package v2): `sites`, `site_facilities`, `transmission_lines`, `turbines`, `curtailment_regimes`, `turbine_curtailment_regimes`, `site_references`, `taxa`, `sampling_locations`, `sampling_location_dimensions`, `sampling_location_*`, `surveys` (with their search effort), `survey_covariates`, `observations`, `opportunistic_observations`. Vendored from a pinned commit with `SHA256SUMS`; Public refused (§6.1) | `renewable_wildlife_obs.*`, `core.site`, `effort.v_plot_effort`. `sampling_location_dimensions`, `sampling_location_facilities` (including fencing) and `sampling_location_solar_arrays` fold into `sampling_location`. `site_references`, `turbines`, `transmission_lines`, `curtailment_regimes`, `turbine_curtailment_regimes`, `sampling_location_turbines`, `sampling_location_powerlines` and `sampling_location_geometries` are validated and archived but not loaded (no Warehouse table yet; the load warns when they have rows); `;`-separated fields (`behavior`, `managementMethods`) become text[] |
| `rewi_passive_acoustic_1_0_0` | REWI Passive Acoustic 1.0.0 from the REWI portal standards (Data Package v2), vendored from the same commit: the core site and sampling location tables (stations), `deployments`, `deployment_covariates`, `recordings`, the core `classification_runs`, `identifications`, `presence`. Public refused (§6.1) | none: validated and stored only (no `warehouse:` block). Loading is planned (§15, item 14) |
| `rewi_camera_trap_1_0_0` | REWI Camera Trap 1.0.0 from the REWI portal standards (Camtrap DP 1.0.2 with REWI names), vendored from the same commit: the core site and sampling location tables (camera stations), `deployments`, `media`, the core `classification_runs`, `identifications` (per image or per event, with reviews). Preferred to `camtrap_dp_1_0_2` for new camera data. Public refused (§6.1) | none: validated and stored only. Loading is planned by extending the `camtrap` schema (§15, item 14) |
| `unvalidated` | Built-in pseudo-type: any file, any format | none: blob only |

### 4.5 Form, save flow and type lock

- **Dataset form.** `rewi_package_type` is a select with choices from `h.rewi_package_type_choices()`; the last choice is "Other data – not a data package (unvalidated)". The `rewi_package_type_lock` validator rejects any change of type while the dataset has non-supplementary resources.
- **Resource form.** `validation_template` is a select with choices from `h.rewi_validation_template_choices(field)`, the existing helper name, now filtered to the parent dataset's type roles plus `supplementary`.
- **`_apply_template`** (existing, generalised):
  - an absent key does nothing;
  - an empty key or `supplementary` sets `schema = ''`;
  - otherwise the key is resolved **only via registry lookup**, so the traversal guard still holds;
  - an unknown key raises `ValidationError({'validation_template': [...]})`;
  - it sets `resource['schema']` to the descriptor text and `resource['rewi_resource_role']` to the role.
- **For `unvalidated` datasets**, every resource gets `schema=''` and `rewi_resource_role='blob'`.
- **Optional data-package import** (`rewi_package_import`, [R32](requirements.md#r32 "Frictionless data packages, not Trapper")). Upload a `datapackage.json` or a `.zip`, choose the type, and the action creates one resource per descriptor resource, with its role taken from the resource `name`.

### 4.6 Unvalidated data

*Requirements:* [R9](requirements.md#r9 "Warn that non-package data are unvalidated") (warn that non-package data are unvalidated); [R10](requirements.md#r10 "Unvalidated data stay as files") (unvalidated data stay as files).

- **Ack required.** `rewi_unvalidated_ack` (checkbox) is required when `rewi_package_type == 'unvalidated'`. It is **skipped** when `rewi_harvest_source` is set, i.e. for harvested records, which carry their own provenance notice.
- **Computed status.** `rewi_package_validation_status = 'unvalidated'` is computed and indexed in Solr.
- **Warning.** Snippet `rewi/snippets/unvalidated_warning.html`, shipped by rewi_schemas and styled by the theme. It is included in `package/read_base.html`, `package/resource_read.html`, the search result item and the unified search card. Text: **"Unvalidated data: these files have not been checked against a REWI data-package schema. They are stored as files only and are not included in the Wildlife Evidence Warehouse."** Harvested records add "Harvested from <source>".
- **Kept out of tables, three ways:**
  1. `IXloader.can_upload(resource_id)` returns `False`, so the datastore is not used either. This interface was confirmed to exist in xloader 2.6.0.
  2. `IDataValidation.can_validate` returns `False`.
  3. The Warehouse loader refuses the package, and `lineage.load_run` has the constraint `CHECK (package_type <> 'unvalidated')`.

  Only a `lineage.unvalidated_blob` row (hash, size, mimetype, facilities) is written.
- **Supplementary resources** inside typed datasets are treated the same way: blob only.

### 4.7 Fields filled from the data

A dataset's descriptive fields are filled from its uploaded data, for
every package type, whether or not it is warehoused
(`packages/derive.py`).

**Manifest.** The `derive:` block names the columns. Each key defaults to
an existing manifest key, so most types declare only `rewi_facilities`;
`false` turns a key off.

| `derive:` key | Fills | Default source | Rule |
|---|---|---|---|
| `rewi_states` | `rewi_states` | `spatial_extent` | the states the points lie in |
| `rewi_taxa` | `rewi_taxa` | `taxon_field` | distinct cleaned names, at most `loader.MAX_TAXA` (500) |
| `temporal` | `temporal_start`, `temporal_end` | `temporal_extent` | the earliest start date and the latest end date (`YYYY-MM-DD` prefix) |
| `rewi_facilities` | `rewi_facilities` | none | `{resource, field, pattern?, as?}`: every `pattern` match (group `code`) is a reference; `as: eia` reads an EIA plant number as the alias `EIA-<n>` |

Shipped facility sources: Camtrap `deployments.deploymentGroups`
(`facility:<code>`), movement `reference-data.study-site` (the same
pattern), operations `schedule.facility_code`, facility
`facilities.facility_code`, and REWI Observational `site_facilities.eiaPlantCode`
(`as: eia`). The registry checks every named column exists, as for the
extent keys.

**When.** At package validation (§5.2, step 3), and only when the package
is valid: the job reads the validated files and adds the result to the
same `rewi_internal` `package_patch` that records the verdict. If that
patch is rejected, the verdict is written alone. A data-package import
(§4.5) runs the same derivation on the archive's files at once, so the
owner sees the fields before validation finishes; validation then confirms
or refreshes them.

**States** come from `access.geo.states_for_points`: the bundled Census
1:20m state boundaries that already generalise study areas (§6.6), a
point placed in the state containing it, or the nearest within 50 km
(coastal sites). Points are rounded to 0.01° first, so a GPS track costs a
few thousand lookups. This needs no database. `core.us_state` was not used
here because it is loaded only where `load-boundaries` has run, and
validation must work for types that are never warehoused. The Warehouse's
1:500k result refines the value at promotion.

**Facilities** must be known facility codes, because `rewi_facilities`
links the dataset to `core.facility`. References are resolved through the
`loader` role the `evidence` worker already holds
(`facilities.known_codes`): a facility code, or an unambiguous alias such
as `EIA-65511`, becomes its `facility_code`. Unknown references are left
out and listed in a note. If the Warehouse cannot be reached, the field is
left alone with a "could not be checked" note.

**Merge: blanks only** (`derive.merge`, shared with the Warehouse
write-back, §5.3 step 7):

- `rewi_derived_fields` (JSON `{field: value derived}`) records what was
  derived. A field is written when it is blank, or when it still equals
  its recorded value, so an untouched derived value follows the data.
- Any other value is the owner's: it is never overwritten and its record
  is dropped. An owner who empties a field gets it filled again.
- Where the data says more than the owner's value, a note is kept in
  `rewi_derived_notes` (`[{field, kind, values, more?}]`): `also` (list
  values the owner's list lacks), `earlier` / `later` (dates outside the
  owner's range), `unknown_facility` and `facility_unchecked`. Each source
  replaces only the notes of the fields it speaks for.
- Both fields are `rewi_internal_only`. `rewi_derived_notes` is shown
  only to members of the owning organization (`access.redaction`, as for
  `rewi_spatial_exact`) and is not indexed, because a note can name values
  from data others cannot download.

**UI.** The dataset form wraps the five fields in
`scheming/form_snippets/rewi_derived.html`, which renders the field's own
snippet (`rewi_form_snippet`) and, while the value is still the derived
one, the text "Filled from your data". The Additional Info table shows
the same label, and editors see the notes above the dataset
(`rewi/snippets/derived_notes.html`).

---

## 5. Ingest, validation and promotion pipeline

*Requirements:* [R10](requirements.md#r10 "Unvalidated data stay as files") (unvalidated data stay as files); [R11](requirements.md#r11 "Validate on upload and change") (validate on upload and change); [R12](requirements.md#r12 "Track changes for governance") (track changes for governance).

### 5.1 Resource-level validation (ckanext-validation, qld fork @ `ea14c1cbab50`)

At the pinned SHA, the fork reads **only** `run_on_create_async` and `run_on_update_async`. Sync mode is their inverse, and `IDataValidation.set_create_mode(context, data_dict, current_mode)` and `set_update_mode(...)` override it. The judges confirmed this. **There are no `run_on_*_sync` keys; do not set them.**

```
ckanext.validation.run_on_create_async = true
ckanext.validation.run_on_update_async = true
```

`rewi_schemas` implements `set_create_mode` and `set_update_mode`: a file at or below its type's `sync_validation_max_bytes` (fallback `rewi.validation.sync_max_bytes = 10485760`) returns `'sync'`, and anything larger returns `'async'`.

- **Sync** raises `ValidationError`, so the uploader sees the report on the form.
- **Async** saves with `validation_status = pending` and validates in `ckan-worker`.

### 5.2 Package-level validation and promotion

Per-resource validation cannot check cross-table foreign keys (observations → media → deployments), required resources or the profile. So:

1. **Fingerprint.** The `rewi_schemas` hooks `after_dataset_create`, `after_dataset_update` and the resource after-hooks compute a fingerprint: sha1 over the sorted tuples `(resource_id, last_modified, size, validation_status, validation_template)` plus the package type. Metadata-only edits do not change it.
2. **Debounced job.** If the fingerprint changed and the context is not `rewi_internal`, enqueue `ckanext.rewi_schemas.packages.jobs.validate_package(package_id, fingerprint)` on queue `evidence` with `job_id = "rewi-validate-<package_id>"`.
3. **The job:**
   - waits until no resource is `pending`;
   - builds `datapackage.json` in memory from the registry profile and the local upload paths;
   - runs `frictionless.Package(descriptor).validate(checks=...)`;
   - writes a `rewi_package_validation` row (`id`, `package_id`, `fingerprint`, `package_type`, `type_version`, `status`, `report jsonb`, `activity_id`, `created`);
   - calls `package_patch` with `rewi_package_validation_status` / `rewi_package_validated_at` under `ignore_auth`, setting `context['rewi_internal'] = True` so the hooks do not fire again. For a valid package the same patch fills blank descriptive fields from the files (§4.7);
   - calls `IRewiPackageValidation.after_package_validation(...)` on every implementer.
4. **Promotion.** `rewi_warehouse` implements that hook. On `success`, with a fingerprint different from the last succeeded `load_run`, it enqueues `ckanext.rewi_schemas.warehouse.jobs.promote_package(package_id, fingerprint)`, but only while the dataset is contributed to the Warehouse and not under embargo (§6.7). Otherwise the package stays valid but unloaded, and the org dashboard counts it.
5. **Failure keeps the last good load.** The previous succeeded `load_run` stays current. The dataset shows "Warehouse data is from the last valid version (<date>)". Evidence never disappears just because an owner is in the middle of an edit.

```mermaid
sequenceDiagram
  autonumber
  actor U as Data Manager
  participant C as CKAN web (rewi_schemas)
  participant V as ckanext-validation
  participant Q as Redis queue
  participant W1 as ckan-worker
  participant W2 as ckan-worker-evidence
  participant FS as filestore / evidence_archive
  participant EV as rewi_evidence
  U->>C: resource_create (type role key, file)
  C->>C: _apply_template -> schema, rewi_resource_role
  C->>V: set_create_mode(size)
  alt size <= sync_validation_max_bytes
    V-->>C: sync report (ValidationError blocks save on failure)
  else large file
    C->>Q: validation job (default)
    Q->>W1: run resource validation
    W1-->>C: validation_status success|failure (IPipeValidation.receive_validation_report)
  end
  C->>C: fingerprint changed?
  C->>Q: validate_package(pkg, fp) [queue evidence, debounced]
  Q->>W2: validate_package
  W2->>W2: frictionless Package.validate (profile + FKs)
  W2->>C: package_patch rewi_package_validation_status + fields from the data (rewi_internal)
  W2->>W2: after_package_validation -> success
  W2->>FS: copy inputs to evidence_archive/pkg/load_id (+sha256)
  W2->>EV: COPY into staging.r<load>_<role>
  W2->>EV: mapping.load(): resolve facility, site, taxon
  W2->>EV: one transaction: DELETE pkg slice, INSERT, old load superseded
  W2->>C: package_patch blank rewi_states/rewi_taxa/temporal, spatial, rewi_warehouse_load_id
  W2->>C: write_audit(warehouse.load)
  W2->>Q: refresh marts (debounced)
```

### 5.3 Promotion job (`promote_package`)

1. Insert a `lineage.load_run` row with status `running`. Refuse if the package type is `unvalidated`, or if any required role is missing or not `success`.
2. **Archive the inputs.** Copy each input file to `<storage_path>/evidence_archive/<package_id>/<load_id>/<resource_id>.<ext>` and record its sha256 in `lineage.resource_version`. The CKAN filestore overwrites a re-uploaded file at the same path, so without this copy rebuilds and lineage would not be reproducible.
   - **Retention:** the current and the immediately previous load per package. Older archives are pruned nightly. This caps storage at about 2× the active data.
3. `COPY` each file into `staging.r<load_id>_<role>`, typed by its Table Schema.
4. Call the mapping `load(conn, staging: dict[str, str], ctx: LoadContext) -> dict[str, int]`, which:
   - resolves facilities (§1.6), sites and taxa;
   - inserts rows with the lineage columns.
5. **One transaction:**
   - under the package's lock, re-check `catalog.package`: if the dataset is no longer contributed, is under embargo or is gone, write nothing and mark the load `refused` (a dataset switched off while it loads never lands);
   - `DELETE` the package's previous rows from every target;
   - `INSERT` the new rows;
   - mark the old `load_run` as `superseded`;
   - update `catalog.package`.
6. Drop the staging tables, then enqueue `refresh_marts` (debounced, `job_id = "rewi-marts"`).
7. Write back to CKAN with `rewi_internal`:
   - `rewi_states` (from `core.us_state`), `rewi_taxa` (matched scientific names) and `temporal_start` / `temporal_end`, through the blanks-only merge of §4.7: they fill blank fields and refine values derived at validation, and never overwrite the owner's;
   - `rewi_facilities` re-checked from the files, for types that derive it, since a facility package's codes become known only with this load;
   - a generalised `spatial` (§6.6), when the study area follows the data;
   - `rewi_warehouse_load_id`.
8. **On failure:** set `status = failed` with warnings, leave the previous load current, and show the failure on the org dashboard.
9. **On dataset delete:** `after_dataset_delete` triggers `retract_package`, which deletes the rows and marks the load `retracted`.
10. **On a tier, contribution or embargo change:** `catalog.package` is updated **synchronously** in `after_dataset_update`, once CKAN commits. Starting to contribute, or an embargo ending, enqueues `promote_package` for a valid package; stopping, or a new embargo, enqueues `withdraw_package` directly from the hook (even if the mirror write fails). `withdraw_package` deletes the rows as in step 9 but keeps the `catalog.package` row, marks the load `withdrawn` and writes `warehouse.withdraw` to `rewi_audit`; a facility register keeps its `core.facility` rows and aliases, which other packages' facility matches point at. The marts refresh immediately after, and count only `catalog.v_warehouse_package` even before the withdrawal has run. The nightly `ckan rewi-warehouse sync-catalog --full` reconciles both ways: it withdraws loaded datasets that are no longer eligible and queues eligible ones whose current files are not loaded (`--dry-run` prints the counts). The rules live in one helper, `warehouse/eligibility.py`, used by `after_package_validation`, `promote_package`, the save hook, the reconcile, `rebuild` and the loader's re-check (step 5).

### 5.4 Governance trail

*Requirements:* [R12](requirements.md#r12 "Track changes for governance") (track changes for governance).

1. **CKAN `activity` plugin.** Records a full snapshot for every create, update and delete, including resource changes.
2. **`rewi_audit` table** (CKAN DB: `id`, `ts`, `actor_id`, `action`, `object_type`, `object_id`, `org_id`, `detail jsonb`). It is filled through an `ISignal` subscription to `toolkit.signals.action_succeeded` for actions that core activity does not record, and through direct `write_audit(...)` calls:
   - `member_create`, `member_delete`, `organization_member_create`, `organization_member_delete`, `user_invite`;
   - `rewi_membership_request_*`, `rewi_access_request_*`, `rewi_access_grant_revoke`;
   - tier changes (old → new), contribution changes, embargo changes, package-type changes;
   - Warehouse load, fail and retract events.
3. **Validation history.** ckanext-validation's `validation` table plus `rewi_package_validation`. Both are append-only per fingerprint.
4. **Warehouse lineage.** `lineage.load_run` ↔ `ckan_activity_id`, plus `lineage.resource_version` with sha256 and archive URI.
5. **Governance tab.** `/dataset/<id>/governance` (`rewi_access` blueprint) merges all four timelines. Org members and sysadmins see everything. Others see the activity stream without snapshot detail.
6. **Protecting the trail:**
   - `ckan.auth.public_activity_stream_detail = false`.
   - When a dataset moves to `private`, the `rewi_access` `action_succeeded` subscriber **synchronously** re-labels its earlier activities: `UPDATE activity SET permission_labels = ARRAY['member-<org_id>'] WHERE object_id = :pkg`. This runs in a fresh session after commit. A nightly `ckan rewi-access reconcile-activity` catches anything missed. During any window only activity titles are visible, never snapshots.
   - On 2.12, `activity_delete` and `ckan clean activities` are restricted to sysadmins, and only when `rewi.governance.allow_activity_purge = true`.

---

## 6. Access tiers and enforcement points

*Requirements:* [R1](requirements.md#r1 "Three ways to share data") (three ways to share data); [R2](requirements.md#r2 "Metadata open to all, downloads for signed-in users") (metadata open to all, downloads for signed-in users); [R17](requirements.md#r17 "Self sign-up") (self sign-up); [R18](requirements.md#r18 "Organizations accept members") (organizations accept members); [R19](requirements.md#r19 "Only organization members upload") (only organization members upload); [R20](requirements.md#r20 "Non-members download Public data only") (non-members download Public data only); [R21](requirements.md#r21 "The three sharing terms") (the three sharing terms); [R22](requirements.md#r22 "Organization roles") (organization roles); [R26](requirements.md#r26 "No joining an organization directly") (no joining an organization directly); [R27](requirements.md#r27 "Only admins add members") (only admins add members); [R28](requirements.md#r28 "Flat organizations") (flat organizations).

### 6.1 Tier model

**Tier names.** The internal value `meta_only` and the label **"Restricted Access"**, used on the form and in the user guides, name the same tier. The docs use the labels Public, Restricted Access and Private, and the stored values in code formatting.

| Field | Values / default | Behaviour |
|---|---|---|
| `rewi_access_tier` | `public`, `meta_only`, `private`; required; **default `meta_only`** (the conservative choice) | Validator `rewi_tier_to_private` sets `data[('private',)] = (tier == 'private')`. The core Visibility select is removed from the form. |
| `license_id` | — | Validator `rewi_tier_license`: **each tier has exactly one licence, set from the tier on every save** (client decision 2026-12-11, §15); the form has no separate licence field, and the tier select is labelled "Access & license". `public` datasets are licensed **CC BY-SA 4.0** (`cc-by-sa`, `rewi.access.public_license_id`). `rewi.access.public_license_ids` defaults to `cc-by-sa` alone, and the form offers no other licence; an API save that sends a different licence for a `public` dataset is refused rather than silently relicensed. The licence covers the files only; contributing to the Warehouse is a separate consent (§6.7). `meta_only` is `rewi-restricted-grant` and `private` is `rewi-hidden` (`rewi.access.meta_only_license_id`, `rewi.access.private_license_id`), whatever was sent. Harvested records are skipped. |
| `rewi_access_tier` | — | Validator `rewi_tier_protected_fields`: `public` is refused when the dataset's package type has columns marked `rewi:sensitive` or `rewi:generalize` (today `rewi_observational_1_0_0`, `rewi_passive_acoustic_1_0_0` and `rewi_camera_trap_1_0_0`), because the portal cannot withhold or round single columns yet (§15, risk 11). |
| `rewi_allow_aggregate_use` | bool, labelled **"Contribute to the Evidence Warehouse"** | Validator `rewi_aggregate_default` (client decision 2026-12-14). `public` and facility registers (`rewi_facility_v1`): forced true. `meta_only` and `private`: **default false**; the owner may contribute, or stop, at any time. Leaving `public` resets it to false unless the same save sent it (a chained `package_patch` records the keys it was sent in `context['rewi_sent_keys']`, because it hands `package_update` the stored dataset; a `package_update`, such as the form, sends what it holds, and an unticked box sends nothing), so a dataset never stays contributed by accident. The form shows the box for every tier, ticked and locked for `public`, and unticks it when the tier leaves `public`. `access/config.aggregate_use_for` applies the same rule when `warehouse/catalog.py` mirrors the dataset into `catalog.package.allow_aggregate_use`. What contributing grants REWI, and what happens to data that are not contributed, is in §6.7. |
| `rewi_embargo_until`, `rewi_embargo_reason` | date (optional), text | Holds back file downloads and Warehouse contribution until the date (§6.7). Validators `rewi_embargo_date_check` / `rewi_embargo_reason_check` (`access/validators.py`): setting or changing the date needs a date in the future, and the reason is optional (client decision 2026-12-15); a date kept as stored is not checked again; clearing it lifts the embargo and drops the reason; harvested records and `rewi_internal` writes are not checked. `access/embargo.py` holds the one definition of "under embargo", which `warehouse/eligibility.py` reuses; the Warehouse mirrors the date into `catalog.package.embargo_until`. |
| `rewi_location_precision` | `exact`, `county`, `state`; **default `county`** | `exact` is allowed only for `public`. See §6.6. |

The custom licence list is `ckan/config/licenses.json`, copied into the image and referenced by `licenses_group_url = file:///srv/app/config/licenses.json`. It contains CKAN's default licences plus `rewi-restricted-grant` ("Owner-managed – files shared by owner grant") and `rewi-hidden` ("Private – files kept within the organization (portal operators can access them)"). CKAN's other licences stay because papers (Crossref import) and harvested DCAT records keep their source licence; the tier licences are for datasets uploaded to the portal. Seeded open-access papers use `cc-by`.

Tiers apply through CKAN's permission labels: non-private datasets get `public` and private ones get `member-<org_id>`. As a result:
- Public and Restricted Access **metadata** is anonymously discoverable ([R2](requirements.md#r2 "Metadata open to all, downloads for signed-in users")).
- Private is visible only to the owning org and to REWI's sysadmins, who operate the portal and can reach every file. "Hidden" is therefore a commitment in the access terms, not a technical barrier against REWI (client decision 2026-12-14, [R21](requirements.md#r21 "The three sharing terms")).

**[R20](requirements.md#r20 "Non-members download Public data only") vs [R21](requirements.md#r21 "The three sharing terms").** A logged-in non-member may download **Public** data only ([R20](requirements.md#r20 "Non-members download Public data only")). There are two exceptions, both chosen by the owner: a time-limited Restricted Access grant the owner approves ([R21](requirements.md#r21 "The three sharing terms")), and membership of a research project the dataset is linked to (§7.3, client decision 2026-12-14). Both are written into the data-sharing terms and the docs.

### 6.2 Roles

*Requirements:* [R22](requirements.md#r22 "Organization roles") (organization roles).

| REWI role | CKAN role | Rights |
|---|---|---|
| Administrator | `admin` | Add and remove members, approve membership requests, everything below |
| Data Manager | `editor` | Create, update and delete datasets; decide access requests |
| Viewer | `member` | Read and download all of the org's data, including Private and Restricted Access |

The labels change through the helper `h.rewi_role_label(role)`, used in the overridden `organization/member_new.html`, `organization/members.html` and `organization/read_base.html`. Msgids are not changed, so "Member" is not renamed across the rest of the site.

### 6.3 Membership

*Requirements:* [R18](requirements.md#r18 "Organizations accept members") (organizations accept members); [R26](requirements.md#r26 "No joining an organization directly") (no joining an organization directly); [R27](requirements.md#r27 "Only admins add members") (only admins add members); [R28](requirements.md#r28 "Flat organizations") (flat organizations).

- **No self-join exists in core.** Every membership action needs the `membership` permission, which is admin only.
- **Request queue ([R18](requirements.md#r18 "Organizations accept members")).** `rewi_membership_request` (`id`, `org_id`, `user_id`, `message`, `requested_role`, `status` pending/approved/denied/withdrawn, `created`, `decided_by`, `decided_at`, `decision_note`):
  - A user requests at `/organization/<id>/request-membership`.
  - Org Administrators see the queue at `/organization/<id>/membership-requests`.
  - Approval calls `organization_member_create` with the role the admin chooses. Its auth requires `membership`, i.e. org admin or sysadmin ([R27](requirements.md#r27 "Only admins add members")).
  - The request itself grants nothing ([R26](requirements.md#r26 "No joining an organization directly")).
- **Settings:** `ckan.auth.user_create_organizations = false`, `user_delete_organizations = false`, `allow_dataset_collaborators = false`.
- **Flat organisations ([R28](requirements.md#r28 "Flat organizations")):**
  - ckanext-hierarchy is not installed.
  - `ckan.auth.roles_that_cascade_to_sub_groups =` is set empty.
  - `chained_action` wrappers on `organization_create` and `organization_update` reject a non-empty `groups`.
  - A chained `member_create` auth denies `object_type == 'group'` when the target is an organization.

### 6.4 Enforcement points

| # | Point | Hook / key | Rule |
|---|---|---|---|
| E1 | Metadata visibility | Core `DefaultPermissionLabels`, driven by `private`, plus a chained `package_show` / `resource_show` / `package_activity_list` that turn the unauthorized case into `ObjectNotFound` | public and meta_only are anonymous ([R2](requirements.md#r2 "Metadata open to all, downloads for signed-in users")); private is org-only, and indistinguishable from a non-existent dataset to a non-member — these reads answer 404, never a 403 that names the private dataset's id ([R21](requirements.md#r21 "The three sharing terms")) |
| E2 | File and redirect download | `IMiddleware.make_middleware` wraps every `app.view_functions[ep]` that `is ckan.views.resource.download`: `resource.download`, `dataset_resource.download`, and `<type>_resource.download` for `project` and `paper`. Confirmed: `make_middleware` runs after `register_package_blueprints`. | `check_access('rewi_resource_download')`. Anonymous users are redirected to `/user/login?came_from=` ([R2](requirements.md#r2 "Metadata open to all, downloads for signed-in users")); others get 403. Writes `rewi_download_event` (`channel = filestore` or `redirect`). |
| E3 | Auth function `rewi_resource_download` | `IAuthFunctions`, **not** `auth_allow_anonymous_access` | Resolves the real `package_id` from the `Resource` row; never trusts the URL. Sysadmin: allow. Org member, any role: allow. `public`: any logged-in user ([R20](requirements.md#r20 "Non-members download Public data only")). `meta_only`: an active grant (`revoked_at IS NULL AND expires_at > now()`, for the whole dataset or this resource), or being listed in `project_members` of the dataset's research project (§7.3). `private`: deny. While an embargo is in force (§6.7), the "any logged-in user" rule for `public` is suspended and the dataset is shared like `meta_only` (grants, project members); org members and sysadmins keep access. One rule in `access/policy.py` (`decide_for_package`, `PackageAccess.can_download`, `sees_exact`), so E4, E6–E8, E15 and E17 follow it. |
| E4 | URL redaction | `IPackageController.after_dataset_show` (mutate in place; skipped when `context['ignore_auth']`) and `after_dataset_search` | Replaces `resource.url` with the gated `/download` URL whenever E3 would deny |
| E5 | Solr leakage | `before_dataset_index` pops `res_url`; `before_dataset_search` whitelists `fl` and `facet.field` for non-sysadmins | Stops URL harvesting through search |
| E6 | Datastore | `@toolkit.chained_auth_function` + `@toolkit.auth_allow_anonymous_access` on `datastore_search` and `datastore_search_sql`, ANDed with E3. Denies `resource_id='_table_metadata'` to non-sysadmins. `ckan.datastore.sqlsearch.enabled = false`. Successful searches logged through `action_succeeded` with `channel = datastore`. | Covers the API, `/datastore/dump/<rid>` and DataTables AJAX |
| E7 | Validation reports (contain cell values) | Chained `resource_validation_show` auth ANDed with E3 | |
| E8 | Previews | `ckan.views.default_views = datatables_view`; `package/resource_read.html` hides view iframes when `not h.rewi_can_download(res.id)` | Anonymous users never see previews ([R2](requirements.md#r2 "Metadata open to all, downloads for signed-in users")) |
| E9 | Upload only by org editors and admins ([R19](requirements.md#r19 "Only organization members upload")) | `ckan.auth.create_unowned_dataset=false`, `create_dataset_if_not_in_organization=false`, `anon_create_dataset=false`, `user_create_organizations=false` | `package_create` needs `create_dataset` on some org |
| E10 | Tier desync | Chained `bulk_update_public` and `bulk_update_private` auth return `{'success': False}` | The tier changes only through validators |
| E11 | Side doors | `allow_dataset_collaborators=false`, `reveal_private_datasets=false`, `public_activity_stream_detail=false`, `public_user_details=false`, `user_create_groups=false` | URL redaction also drops `creator_user_id` (an account id, not dataset metadata, which `public_user_details=false` does not strip from package dicts) for non-members, so it cannot be harvested to forge a session for that account |
| E12 | CSRF | `ckan.csrf_protection.ignore_extensions = false`; `{{ h.csrf_input() }}` in every rewi form | |
| E13 | Gated tiers require uploads | Validator `rewi_require_upload_for_restricted`: `meta_only` and `private` resources must be `url_type == 'upload'` (an external URL cannot be gated). Exempt when a sysadmin sets `context['rewi_allow_links']`. | |
| E14 | Warehouse | Roles and FORCE RLS (§1.4). Apps read aggregates only; marts filter by tier and contribution (`catalog.v_warehouse_package`, §10.2). | |
| E15 | DCAT | Inherits E4 and E5; Restricted Access distributions, and Public ones under embargo (until the date), have `dcat:accessURL` = the request page and no `downloadURL`; private datasets are never emitted | |
| E16 | Apps | Caddy `forward_auth` → `/rewi/app-auth/<slug>` enforces the `audience` in `apps/registry.yaml`; client `X-Rewi-*` headers are stripped | |
| E17 | Study area maps | `rewi_generalize_spatial` stores only `geo.clean` output (no file properties) and publishes county/state boxes in `spatial`; `exact` is refused for datasets naming a sensitive taxon (`access/sensitive_taxa.py`); `rewi_spatial_exact` is stripped on show for everyone but members, sysadmins and active grantees (`PackageAccess.sees_exact`), never indexed, and dropped from old activity snapshots for outsiders. Page maps read geometry only from redacted package dicts; the project overlay never draws Private datasets and generalises Public exact shapes next to restricted ones. Map popups are text, the basemap is served by the portal, and the preview action reads nothing stored. | §6.6 |
| E18 | Dataset comments follow the tier | `access/comments.py` chains every ckanext-comments auth function: only threads on datasets; read and post need a signed-in user who passes `package_show`; a Private thread is NotFound to non-members; moderators are sysadmins and the org's Administrators (`ckanext.comments.moderator_checker`). Comments are not activities; approvals and removals go to `rewi_audit`. | |
| E19 | Hidden organizations and org activities | `access/hidden_orgs.py`: chained `organization_show`/`group_show` auth and `organization_show`, `organization_list` (pre-filtered, since `all_fields` calls organization_show per org) and `organization_autocomplete`; NotFound, never NotAuthorized. `rewi_tier_to_private` forces Private for records of a hidden org. `access/org_activity.py`: Member Added / Access Granted / Access Denied activities on the organization, dropped by `access/activity.py` for non-members on every list and `activity_show`. Project "Request to Join" (`research/join.py`, `rewi_project_join_request`) adds a person to `project_members` on approval by the lead org's Administrators. | §6.3 |

**Sign-up ([R17](requirements.md#r17 "Self sign-up")):**
- `ckan.auth.create_user_via_web = true`
- `create_user_via_api = false`
- `ckan.recaptcha.publickey` / `ckan.recaptcha.privatekey`
- Email verification (`access/verification.py`, `rewi.access.email_verification`, default on): a self-registration (anonymous `user_create`, chained) leaves the account `pending` and mails a one-time activation link (`/account/verify/<token>`, SHA-256 of the token in `user.plugin_extras`, expiry `rewi.access.verification_hours`). CKAN refuses log-in to non-active users. Invitations, sysadmin-created and seeded users are not asked. Without SMTP the link is logged; `ckan rewi-access verify-user` activates by hand. Membership requests show Administrators the requester's email and account age.

### 6.5 Restricted Access request and grant workflow

*Requirements:* [R21](requirements.md#r21 "The three sharing terms") (the three sharing terms).

**Tables** (CKAN DB; alembic in `ckanext/rewi_schemas/migration/rewi_access/`, which is where CKAN 2.11 looks: `_resolve_alembic_config` trims the plugin class's directory back to the first package below `ckanext/` and appends `migration/<plugin>/`; applied with `ckan db upgrade -p rewi_access`):
- `rewi_access_request`: `id`, `package_id`, `resource_id` NULL, `org_id`, `requester_id`, `intended_use`, `message`, `requested_days`, `terms_accepted bool`, `status`, `created`, `decided_by`, `decided_at`, `decision_note`.
  - Partial unique index: one `pending` request per (requester, package).
- `rewi_access_grant`: `id`, `request_id`, `package_id`, `resource_id` NULL (NULL = whole dataset), `user_id`, `granted_by`, `granted_at`, `expires_at NOT NULL`, `revoked_at`, `revoked_by`.
  - Index on `(user_id, package_id)`.
- `rewi_download_event`: `id`, `ts`, `resource_id`, `package_id`, `org_id`, `user_id`, `tier`, `channel` (`filestore`/`redirect`/`datastore`/`datastore_dump`), `grant_id`.
  - Index on `(org_id, ts)`.

**Config** (declared through `IConfigDeclaration`): `rewi.access.default_grant_days = 90`, `rewi.access.max_grant_days = 365`.

**Actions** (also available at `/api/3/action/...`):

| Action | Auth |
|---|---|
| `rewi_access_request_create` | Logged in, tier is `meta_only` or `public` under embargo (`policy.takes_requests`, §6.7), caller is not an org member, no pending request |
| `rewi_access_request_list` | Own requests, or org admin/editor for the org |
| `rewi_access_request_decide` | `package_update` on the dataset (admin/editor) |
| `rewi_access_request_withdraw` | The requester |
| `rewi_access_grant_list` | The grantee, or org admin/editor |
| `rewi_access_grant_revoke` | `package_update` on the dataset |

**Pages:**
- `/dataset/<id>/request-access` (GET form, POST)
- `/organization/<id>/access-requests`
- `/access-request/<id>/decide` (POST)
- `/access-grant/<id>/revoke` (POST)
- `/user/<name>/access`

**Mail.** `ckan.lib.mailer.mail_user` sends a notice to the org's admins and editors on a new request, to the requester on a decision, and a reminder 7 days before expiry.

**Cron.** Daily `ckan rewi-access expire` marks expired grants and requests and sends the reminders. E3 checks `expires_at` on every request, so expiry never depends on cron.

```mermaid
stateDiagram-v2
  [*] --> pending: rewi_access_request_create\n(logged-in non-member, tier meta_only)
  pending --> withdrawn: requester withdraws
  pending --> denied: owner decides deny (note)
  pending --> approved: owner decides approve\n(scope, expires_at <= max_grant_days)
  pending --> expired: no decision within 30 days (cron)
  approved --> grant_active: rewi_access_grant created
  state grant_active {
    [*] --> downloadable
    downloadable --> downloadable: download via E2/E3\n(rewi_download_event.grant_id)
  }
  grant_active --> grant_expired: expires_at passed (E3 checks now())
  grant_active --> grant_revoked: rewi_access_grant_revoke
  denied --> [*]
  withdrawn --> [*]
  expired --> [*]
  grant_expired --> [*]
  grant_revoked --> [*]
```

Every transition writes a `rewi_audit` row.

### 6.6 Location privacy

Every dataset and project has an optional **study area**, given on the form as a GeoJSON, KML or KMZ file, drawn on a map or pasted (`access/templates/scheming/form_snippets/rewi_study_area.html`). The build plan and its reviews are in [docs/developer/study-area-plan.md](developer/study-area-plan.md).

- **Cleaning.** `geo.clean` never trusts the input: size (1 MB, 1,000 shapes, 50,000 points), nesting, NaN and non-numeric coordinates, the coordinate system and KML entities are checked before any geometry work. Only coordinates survive: names, descriptions and other properties are dropped. The result is made valid, rounded to 6 decimals, simplified to 5,000 points and normalised, so cleaning is idempotent.
- **Exact geometry is hidden from outsiders.** The validator `rewi_generalize_spatial` (on `rewi_location_precision`, which navl validates before the other spatial fields) stores the cleaned geometry in `rewi_spatial_exact` and the generalised one in `spatial`. `after_dataset_show` strips `rewi_spatial_exact` for everyone except members, sysadmins and people holding an active grant on a Restricted Access dataset (`PackageAccess.sees_exact`: they can download the locations anyway). It is never indexed.
- **Generalisation.** `county` and `state` give one box per state around the county clusters or states the area lies in (`geo.generalize_with_places`), using bundled Census 1:20m boundaries (`access/geo/`). Three rules stop a box narrowing a site below a cluster of counties: an area under 10 km across is placed in the one county holding its representative point (never the envelope of every county it touches, which would pin it to a county line); a coastal site uses the nearest county within 50 km; and counties under 2,500 km² (equal-area) are merged with neighbours into fixed clusters (`access/geo/county_clusters.json`, `geo.build_county_clusters`). Outside the US a grid cell is used, widened at high latitude. `exact` is allowed only for Public datasets, and never for projects. For a dataset whose research project also has non-public datasets, `exact` needs `rewi_spatial_confirmed` (the form's "I understand"), which is stored and cleared when the precision changes (client decision 2026-11-20).
- **Sensitive taxa.** A dataset whose `rewi_taxa` include a taxon on REWI's sensitive-taxa list cannot show an exact study area (`access/sensitive_taxa.py`, client decision 2026-12-08). The list is `core/vocabularies/sensitive-taxa.csv` in the REWI portal standards, maintained by REWI scientists and vendored like the rest of the standards (§15, risk 12); `rewi.sensitive_taxa.path` can name another file. A `genus` row covers every species in the genus, and `deprecated` rows are ignored. A save that chooses `exact` for such a dataset is refused, naming the taxon. When the taxa arrive later (filled from the data, §4.7) or the record is harvested, the area is shown at county level instead, with a note that only the owning organization sees. If the list cannot be read, `exact` is refused for every dataset that names taxa. Until the list is filled in, no taxon is blocked.
- **Source.** `rewi_spatial_source` (`upload`, `drawn`, `data`, `harvest`) only decides whether a Warehouse load may replace the area with the data's extent (`warehouse/jobs.area_follows_data`): an area the owner gave always wins. It never gates privacy.
- **Maps.** The dataset page shows the area under "Access & use", with the exact shape as a second layer only when the redacted package dict holds it. The project page draws the project's area, its datasets' areas (per viewer, from a `package_search` as that viewer; Private datasets only counted) and its facilities on one map with a table. The basemap is Census outlines served by the portal (`/study-area/boundaries/`), so no third party learns which area a page shows. An OpenStreetMap street map (`rewi.study_area.tiles_url`, on by default, switchable per map and removable in config) sits underneath; its tiles are never requested above zoom 9 and send only the portal's origin as the Referer.
- **Solr, DCAT and the Insights coverage page** only ever see the generalised `spatial`.
- **Maintenance.** `ckan rewi-access reclean-spatial` re-cleans and re-generalises every stored area without creating activity; run it after upgrading and after changing the generalisation rules.
- **Facilities.** `core.facility.location_confidential` is set to true by default when the facility was loaded from `meta_only` or `private` packages. Public marts use `geom_public`.

### 6.7 Evidence Warehouse contribution and embargo

Client decisions 2026-12-14 and 2026-12-15 (§15, Q3), superseding "pooling follows the licence" of 2026-12-11.

A dataset has three independent settings: its **tier**, which says who outside the organization can see and download it (§6.1); whether it is **contributed** to the Evidence Warehouse; and an optional **embargo**. The licence covers the files; contribution is a separate consent.

**Contribution** (`rewi_allow_aggregate_use`, labelled "Contribute to the Evidence Warehouse"):

- **What it grants REWI.** REWI may load the data into the Warehouse, analyse them, use them in pooled statistics and models (§10.2, §10.6), and give outside analysts access to Warehouse data through a Warehouse access request that REWI approves (below).
- **Only contributed data are loaded.** A valid package is promoted only while it is contributed and not under embargo (§5.2). Data that are not contributed are still validated, listed and downloadable on their tier's terms, and `catalog.package` still mirrors their metadata, but none of their rows enter the domain schemas. REWI analysts therefore see contributed data only, by construction rather than by row rules.
- **Owners can change their minds.** Contributing at any time promotes the latest valid version; stopping retracts its rows (§5.3, step 10) and takes it out of the marts, which refresh immediately. Models keep the data until their next weekly fit (§10.6).
- **Owners can see what is not contributed.** The org dashboard (§10.3) shows every member how many of the organization's valid datasets are not contributed and lists them; Administrators, Data Managers and sysadmins can contribute them from there, one at a time or up to 25 together. Stopping stays in the dataset form, because it removes data from the Warehouse and the pooled results.
- **Consent** (client decision 2026-12-15, `access/consent.py`). Turning contribution on for a dataset whose owner chooses (not Public, not a facility register) needs the statement "I confirm that I have the appropriate permissions and data sharing agreements to contribute this data.": the form's `rewi_contribution_consent` checkbox, the dashboard's confirmation dialog, or `rewi_contribution_consent: true` from an API client. `rewi_aggregate_default` refuses the save without it; it is not asked again for a dataset that already contributes by its owner's choice, nor for `rewi_internal` writes and harvested records. It is never stored on the dataset: the `dataset.aggregate_use_change` audit row records `consent: true`, and `via: org_dashboard` when the change came from the dashboard. For Public data and facility registers the form shows the statement as text.
- **Any tier may contribute.** Public data always are, and so are facility registers (`rewi_facility_v1`): they are reference data that only sysadmins create, and every contributor's data are matched against their facilities. A Private dataset can be contributed, so an organization can keep its records hidden from other users and still share its data with REWI; a Restricted Access dataset can be contributed while its owner keeps deciding who outside REWI gets the files.

**Warehouse access requests** (outside analysts):

- An analyst outside REWI asks for access to the Warehouse and states the intended use. REWI sysadmins approve or deny. Contributing is the owners' consent, so they are not asked, but every organization whose contributed data a grant covers is notified, and the grant is listed on its org dashboard.
- An approved grant is a named, expiring `wha_<name>` login with the `wh_analyst_ext` role (§1.4), reached through the SSH tunnel as for REWI staff. `wh_analyst_ext` reads contributed data and the reference tables only: not the catalog of other datasets (which names Private datasets and hidden organizations), `staging` or `lineage`. Logins are created by locked-down SECURITY DEFINER functions held only by the evidence worker and cron, and PostgreSQL enforces the expiry (`VALID UNTIL`); the analyst sets the password on the portal and only its hash is stored. Expiry or revocation removes the login. Requests, decisions, logins and expiries are written to `rewi_audit`.
- *Requests* (client decisions 2026-12-15). Any logged-in account with an email address asks at `/warehouse-access/request` (name, institution, position, purpose, data wanted, end date at most `rewi.warehouse_access.max_days` = 365 days ahead, an optional OpenSSH public key shown to sysadmins only, and the accepted version of the terms, docs/access-terms/warehouse). Tables `rewi_warehouse_access_request`, `rewi_warehouse_grant`, `rewi_warehouse_grant_org` (rewi_access revision `d5e8a1c3f7b2`). Requests are pending, approved, denied, withdrawn or expired (60 days undecided, `ckan rewi-access expire`); renewal is a new request. Requesters see theirs at `/user/<name>/warehouse-access`.
- *Review.* Sysadmins decide at `/ckan-admin/warehouse-access` (`rewi_warehouse_access_request_create/list/withdraw/decide/revoke`, `rewi_warehouse_grant_list`, in `warehouse/analysts/actions.py`). Approving may shorten the end date, confirms the login name (`wha_` + the sanitised user name), can make the grant download-only (no login), and sets the **scope**: package types, organizations, states, species and years, each empty for "all". Denying needs a reason, which is emailed.
- *Password.* Approval emails a one-time link (32 random bytes; only its SHA-256 is stored; 7 days; single use). The analyst sets a password of at least 14 characters; the web process turns it into a SCRAM-SHA-256 verifier at once and stores only that, and the evidence worker's job (`analysts/jobs.provision_login`) creates the login through `gatekeeper.wha_create` and deletes the verifier. No password is emailed or logged. Each login has VALID UNTIL the grant's end, CONNECTION LIMIT 2, `default_transaction_read_only`, 15-minute statement and idle-in-transaction timeouts, and no TEMP or CREATE.
- *Notices.* At approval, the Administrators of every organization with data in the scope get one email (analyst, institution, purpose, scope, end date); an organization whose data first load into an active grant's scope is told at once (`analysts/notify.after_load`, from the load-success path of `warehouse/jobs._run`); `rewi_warehouse_grant_org.notified_at` makes it once per grant and organization. The org dashboard lists the grants covering the organization's data to every member (§10.3).
- *Downloads.* On their Warehouse access page analysts can prepare an extract (`analysts/extract.py`, on the evidence worker): a zip of one CSV per table, `datasets.csv` with what to cite (dataset id or "Withheld", package type and version, mapping version, load date), and an Excel workbook when it fits; built in one read-only snapshot from the same `ext_package_ids_for(scope)`, capped at `rewi.warehouse_access.extract_max_mb` (200). Stored privately under `rewi.warehouse_access.extract_path` with a random name (not a CKAN resource), downloadable only by the grant's user while it is in force, audited (`warehouse_access.download`), and deleted on revocation or expiry.
- *Revocation and expiry.* Sysadmins revoke on the review page; the evidence worker drops the login (ending its sessions) and deletes the extract. The nightly `ckan rewi-warehouse analyst-logins sync` (§12.3) records expiries, drops ended and stray `wha_` logins (only members of `wh_analyst_ext`, never staff), retries failed steps, catches up organization notices, warns analysts 14 days before the end, deletes stray extract files, and asks the maintainers (sysadmins) to remove the SSH tunnel account. Setting up the tunnel account stays manual (docs/maintainer/warehouse.md).
- *Audit.* `warehouse_access.request_create`, `decide`, `withdraw`, `request_expire`, `password_link`, `password_set`, `login_created`, `login_failed`, `revoke`, `expire`, `login_dropped`, `org_notified` (with the organization), `extract_request`, `extract_built`, `download`.
- Precise locations are visible to outside analysts for data in scope (no generalisation for this role).

**Embargo** (`rewi_embargo_until`, and an optional note `rewi_embargo_reason`, client decision 2026-12-15):

- Until the date, the files are not open to everyone the tier would allow (for Public, every logged-in user), and the data are not loaded into the Warehouse even if contributed. The owner can still share them: grants approved during an embargo work at once (requests are also accepted for an embargoed Public dataset), and members of a research project the dataset is linked to can download it (E3). The metadata stay as visible as the tier allows, marked "Embargoed until <date>". The embargo ends at 00:00 UTC on the date.
- When the embargo ends, both are released together: the files become available on the tier's terms, and a contributed, valid package is promoted. Downloads follow the date on every request; a nightly `ckan rewi-access lift-embargoes` job (§12.3, `access/embargo_lift.py`) records the release (one `dataset.embargo_ended` audit row per dataset and date), queues the promotion of a contributed, valid package (`warehouse/jobs.follow_eligibility`) and reminds the owning organization's Administrators and Data Managers 14 days before the end date (`rewi.access.embargo_reminder_days`; once per date, `dataset.embargo_reminder`). It never edits the dataset.
- Setting, extending, shortening or lifting an embargo is written to `rewi_audit` (`dataset.embargo_set`, `_extend`, `_shorten`, `_lift`, by the `package_create` / `package_update` subscribers of `access/audit.py`) with the actor and `{old, new, reason}`, and shown on the Governance tab (§5.4); the org dashboard lists current embargoes (§10.3). Replacing a date that has passed counts as setting a new embargo. The dataset page shows an "Embargoed until <date>" badge (`theme/badges.py`) and a note on the Access & use card and the request-access page.

**Projects and papers need discoverable datasets.** A dataset linked to a research project, or listed as a paper's related dataset, must be Public or Restricted Access, and projects are never Private (§7.2).

---

## 7. Research project as the primary unit; papers

*Requirements:* [R5](requirements.md#r5 "Research projects as the primary unit") (research projects as the primary unit).

### 7.1 Decision: projects and papers are scheming dataset types

The judges verified that CKAN 2.11's `package_membership_list_save` **silently drops** group links for users who are not members of that group. Keeping projects as CKAN groups would therefore break dataset↔project linking for partner organisations. Groups are also absent from `package_search` (needed for [R16](requirements.md#r16 "One search for datasets, projects and papers")) and get no tier, activity stream or DCAT output.

Projects and papers are therefore dataset types, which gives them all of the following for free:
- Solr ranking with the other types;
- facets;
- DCAT;
- the activity trail;
- `owner_org`;
- a tier.

### 7.2 Schemas

**`schemas/rewi_project.json`** (`dataset_type: project`, URL `/project/<name>`):

| Field | Notes |
|---|---|
| `title`, `name`, `notes` | |
| `project_status` | planned / active / complete |
| `start_date`, `end_date` | isodate |
| `principal_investigator`, `funding_source`, `project_url`, `image_url` | |
| `owner_org` | Lead org |
| `partner_orgs` | Multi org ids |
| `project_members` | Repeating subfields `{user, role: PI\|Co-I\|Data Manager\|Field Lead\|Contributor}`, checked by `rewi_user_exists` |
| `rewi_facilities` | Facility codes, with autocomplete from `/api/3/action/rewi_facility_autocomplete` |
| `spatial` | Study area |
| `taxa_focus`, `methods`, `tag_string` | |
| `rewi_access_tier` | `public` (default) or `meta_only`; never `private` (client decision 2026-12-14). A project page holds no data, so both tiers show it to everyone. Hidden organizations, whose records must be Private (E19), therefore cannot lead projects; their people can still join other organizations' projects. The project schema offers only these two; `rewi_project_tier_default` refuses `private`, also for a project still stored as Private, and `rewi_project_lead_visible` refuses a hidden lead organization with its own message. Existing Private projects of visible organizations become Public on upgrade (`ckan rewi-research sever-private-links`, `research/sever.py`); any led by a hidden organization are listed for a sysadmin. |

**`schemas/rewi_paper.json`** (`dataset_type: paper`, URL `/paper/<name>`):

| Field | Notes |
|---|---|
| `doi` | Unique; validator `rewi_doi_unique` |
| `title` | |
| `authors` | Repeating `{name, orcid, affiliation}` |
| `journal`, `year`, `volume`, `pages` | |
| `notes` | Abstract |
| `citation` | Generated |
| `url`, `open_access`, `license_id` | |
| `research_projects` | Multi project ids |
| `related_datasets` | Multi dataset ids; each must be Public or Restricted Access (client decision 2026-12-14) |
| `rewi_facilities`, `rewi_taxa` | |

- `rewi_access_tier` is fixed to `public` (metadata only).
- An optional PDF resource is allowed only when `open_access` is true.
- `owner_org` is the contributing org, or the sysadmin-owned "REWI Library" org for imported papers.
- `rewi_paper_from_doi` prefills the fields from Crossref (`https://api.crossref.org/works/{doi}`).
- `ckan rewi-papers import --csv FILE` handles bulk import. Importing from REWI's existing reference library is an optional later step that needs a client decision.

**Datasets** (`rewi_dataset.json`) gain `research_project` (a project id). It is required for Public and Restricted Access datasets unless `rewi_harvest_source` is set, and **refused for Private datasets** (client decision 2026-12-14): a dataset that joins a project must at least have discoverable metadata. Saving a Private dataset with a project, or making a linked dataset Private, is refused with a message to choose another tier or remove the link. Datasets of hidden organizations, which are always Private (E19), therefore never join projects, and a Private dataset is its own study for the 5/3 rule. The rule is `rewi_private_unlinked` on the dataset's tier (it runs after `research_project`, as navl validates alphabetically) and a check in `rewi_dataset_refs` on the paper side; `rewi_research_project_required` skips Private datasets, and pipeline saves (`rewi_internal`) are exempt. The upgrade command `ckan rewi-research sever-private-links [--dry-run]` removes links made before the rule (Private datasets' `research_project`, Private entries of papers' `related_datasets`), makes Private projects of visible organizations Public, lists those of hidden organizations, writes `research.project_link_severed` / `research.paper_link_severed` / `research.project_made_public` to `rewi_audit` and mails each organization's Administrators once; a second run finds nothing to do.

### 7.3 Links and governance

- **Links are stored on the child.** A dataset links to its project; a paper links to its projects and datasets.
- **Link validator `rewi_can_link_project`.** The editing user must be one of:
  - a sysadmin;
  - a member of the project's `owner_org` or of one of its `partner_orgs`;
  - listed in `project_members`.

  This prevents spam or hostile linking.
- **Project members can download the project's data** (client decision 2026-12-14). People listed in `project_members` can download every non-Public dataset linked to the project, Restricted Access datasets and embargoed ones included (E3). Members of collaborating organizations get this only if they are listed individually. Linking a dataset to a project is therefore a way of sharing its files with the project team; the dataset form says so. Being a project member gives no other rights.
- **The project page** has two tabs, Overview (`project.read`) and Datasets (`/project/<id>/datasets`); CKAN's Groups tab is removed (`research/templates/package/read_base.html`). Overview shows the description, the focal taxa, states and methods rolled up from the project's non-private datasets (`research/rollup.py`; methods are the datasets' data-package types), the key questions, the Collaborators section (lead, collaborating `partner_orgs` and free-text `funding_organizations`), then:
  - **Datasets** (own tab): `package_search fq=+dataset_type:dataset +research_project:<id>`.
  - **Papers:** `fq=+dataset_type:paper +research_projects:<id>`.
  - **Facilities:** a map of `geom_public`.
  - **Effort:** from `mart.project_effort`.

  Datasets the viewer cannot see are counted as "N restricted datasets", with no titles. People are not shown (client review, 2026-11): `principal_investigator` and `project_members` are stored but not displayed, and are left out of the search index text. The sidebar keeps a follower count and CKAN's Follow button for projects.
- **Dataset page.** CKAN's Groups tab becomes **Research Projects** (`/dataset/<id>/projects`): the dataset's project, then the projects of papers that list it in `related_datasets`.
- **Record pages (UX review).** Dataset, project and paper pages open with a header band: badges, a large title, a meta line (organization, project, dates or status; `rewi_page_header`), the description as a lead paragraph and chips for taxa, states and methods. Datasets then show an **Access & use** card (tier, licence, the one action that applies, API, citation); files have a primary Download button and a secondary Explore menu. The sidebar is an "At a glance" box instead of CKAN's followers, organization logo card, social links and licence, and comes after the content on phones. Additional Info leaves out empty fields; a file's schema shows as its data-package type and role, not as Table Schema JSON. A project's effort shows as KPI tiles, with the table collapsed.
- **Taxon groups.** `research/taxon_groups.py` sorts each taxa value into one of 11 groups (paths such as `Mammals/Bats`), by alias, genus or a higher taxon. Records are indexed with `vocab_rewi_taxon_groups` (parents included), and the Taxa filter is one checklist of groups and species: any checked value matches.
- **Organization page.** The organization URL redirects to its About tab (a header with the logo and mission, and a stat strip); the Datasets tab is the same URL with `?q=`, so filters and pages still list. It lists datasets only (`dataset_type:dataset`, added by `rewi_theme`'s `before_dataset_search`), the records the sidebar, the About tab and the dashboard count. A Research Projects tab (`/organization/<id>/projects`) lists the projects it leads or collaborates on, each marked Lead or Collaborator, and a Papers tab after it (`/organization/<id>/papers`, `theme/views.py`) lists the papers it owns. `IFacets.organization_facets` puts the Access filter first and drops the Type filter (the tab lists datasets only) and the redundant Organizations filter.
- **Indexing.** `before_dataset_index` flattens `project_member_ids`, `partner_org_ids`, `paper_doi` and the author names into Solr, and drops a project's `principal_investigator` from the index. A project's `vocab_rewi_taxa` / `vocab_rewi_states` are its own focal taxa plus the roll-up; creating, updating or deleting a dataset reindexes its project. "My projects" (`/dashboard/projects`) uses `fq=project_member_ids:<user_id>`.
- **Warehouse mirror.** Links are copied to `catalog.project`, `catalog.paper` and the `literature.*` link tables.
- **Study definition for the 5/3 rule ([R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users")).** A study is the dataset's `research_project` if it has one, otherwise the dataset itself (`catalog.package.study_id`).

### 7.4 DOI minting (client review, 2026-11): planned, not live

**Status.** DOI minting is an intended feature, not a live one. The code is built but switched off (`rewi.doi.enabled = false` in `30-research.ini`), so no DOIs are minted, the `/doi/<doi>` landing route is unused and the nightly `ckan rewi-doi sync` has nothing to do. Turning it on needs a DataCite test repository (prefix and repository id) for end-to-end testing, then DataCite membership (for example through the Lyrasis consortium) and `rewi.doi.production_site_url` for production; the steps are in [`docs/maintainer/config-reference.md`](maintainer/config-reference.md#doi-minting). The rest of this section describes the design as it will work once enabled.

Sysadmins mint DataCite DOIs for datasets and papers (`research/datacite.py`, the REST client and the metadata mapping; `research/minting.py`, the CKAN side). The `rewi_doi` table (`migration/rewi_research`) holds every DOI, its state (draft, findable, registered) and a tombstone; there is no foreign key to `package`, because a DOI outlives its record.

- **Eligible:** an active dataset or paper, Public or Restricted Access, not harvested, not failed validation, without a DOI of its own (a paper keeps its publisher DOI).
- **Lifecycle:** Reserve (DataCite draft, deletable) → Publish (findable, permanent) → Withdraw (`event: hide`, registered). Edits after publishing are sent by a background job; `ckan rewi-doi sync` (cron) retries failures.
- **Landing URL:** `<site>/doi/<doi>` redirects to the record while the visitor can see it and otherwise answers 410 with the tombstone (the metadata last sent, never current fields).
- **Guards:** a dataset with a findable DOI cannot be made Private (`rewi_doi_tier_guard`) or deleted (chained `package_delete` auth) except by a sysadmin; a minted DOI cannot be typed into another record or replaced (`rewi_doi_normalize_unique`).
- **Metadata:** built from an anonymous `package_show` (so through the E4 redaction) through an explicit field list: no emails, file URLs or exact geometry; places are state names.
- **Output:** `package_show` and search results carry a findable DOI as `doi` (when the record has none) and `rewi_doi`, so citations and the DCAT `adms:identifier` export use it unchanged.
- **Credentials:** `REWI_DATACITE_PASSWORD` from the environment only; the production API is refused unless `ckan.site_url` equals `rewi.doi.production_site_url`.

### 7.5 Migration of existing code

`research_project_group.json` is retired. Its fields move unchanged into `rewi_project.json`, and the file is deleted with a commit message that explains the change. This is a deliberate break from the original "projects are groups" note in that file. It costs nothing, because the group schema was never wired into any config. `about_url` is standardised on one GitHub org in all schema files and `setup.py`.

---

## 8. Unified search

*Requirements:* [R16](requirements.md#r16 "One search for datasets, projects and papers") (one search for datasets, projects and papers).

- **Route.** `/search` ("Browse") is a `rewi_research` blueprint, the header search target and the **only** page that lists records and organizations. The header's **Browse** link and the home page's Browse row open its tabs. The Browse row's counts are computed as an anonymous visitor (`research/helpers.rewi_browse_counts`: Public and Restricted Access records, visible organizations), so they are the same for everyone and agree with the stat cards. For records it runs **one** `package_search` with:
  - `fq=+dataset_type:(dataset OR project OR paper)`;
  - `include_private=True` (permission labels still apply);
  - `facet.field=["dataset_type","organization","rewi_access_tier","rewi_package_type","rewi_package_validation_status","research_project","rewi_taxa","rewi_states","res_format","tags","year","rewi_taxon_groups"]`;
  - `ext_bbox` support from ckanext-spatial (`ckanext.spatial.search_backend = solr-bbox`).
- **Shared search metadata (required).** Browse finds a record only through the metadata that every searchable record type indexes in the same way. A record type takes part only if it is listed in `SEARCH_TYPES` (`research/config.py`: today `dataset`, `project` and `paper`) **and** writes the shared index keys under the same names and formats:
  - `title`, `notes` and `tags` (free-text search and the Tags filter);
  - `organization` (owner org);
  - `rewi_access_tier`;
  - `rewi_taxa`, `rewi_states` and `rewi_taxon_groups` (lists, one term per value);
  - `research_projects` (the project ids it belongs to, so one filter finds everything linked to a project);
  - `year` (the first year of data, a paper's publication year or a project's start year).

  `rewi_package_type`, `rewi_package_validation_status` and `res_format` are dataset-only filters, so choosing one leaves projects and papers out by design. A record that lacks a shared key, or stores it under another name or format, still appears in unfiltered text search but drops out of every search filtered on that key, without any error. A new record type, or a new filter, must therefore add the key for **every** searchable type (in `before_dataset_index`, `research/indexing.py`) before it is offered on Browse.
- **Results.** One relevance-ranked list of type-specific cards, `rewi/snippets/search_item_{dataset,project,paper}.html`, each with a DATASET / PROJECT / PAPER badge plus the tier and validation badges.
- **Tabs.** All · Datasets · Projects · Papers · Organizations, with counts, inside the search form between the box and the results heading (`rewi/snippets/search_tabs.html`). The record tabs filter on `dataset_type`, which therefore has no sidebar group; it stays a facet because the counts and the API use it. Switching tab keeps the search text and filters and drops the page (and a sort that only applies to the other side of the record/organization split). A request with no `tab` and exactly one `dataset_type` value (old links) is redirected to that type's tab. The heading names the tab and query ("9 datasets for “pronghorn”").
- **Organizations tab.** Organizations are CKAN groups, not packages, so the tab is outside `rewi_search` (the API's `tab=organizations` still means all records). Every organization read goes through `research/org_listing.py`, the only caller of `organization_list`, always as the viewer (never `ignore_auth`); rewi_access's chained `organization_list` removes hidden organizations before CKAN sorts and pages them.
  - The list: `organization_list(q, all_fields=True, sort=title asc|desc, limit, offset)` with `include_dataset_count=False`. CKAN's `package_count` ignores access levels, so it is never shown. `q` matches name, title or description (SQL `ILIKE`), unlike the records' Solr relevance.
  - Each card's "N datasets · M projects · K papers" comes from the viewer's own `package_search` (one rows=0 search per type, limited to the organizations on the page).
  - With a search text or a record filter, "Organizations holding matching records" lists the `organization` facet of the same record search, and a notice says the filters apply to records only. The All tab shows up to three organizations whose names match the search text.
  - **Defense in depth.** Every organization named on the page (the facet, the holders, the sidebar) is intersected with the viewer's `organization_list`. Permission labels already keep a hidden organization's records (always private) from non-members; the intersection covers an index that disagrees (a record made public behind the action layer's back). `tests/research/test_with_access.py` forces that state.
- **Old listing pages.** With `rewi.search.redirect_listing_pages = true` (the default, `30-research.ini`), a `before_request` hook in `rewi_research` answers GET and HEAD to `dataset.search`, `project.search`, `paper.search` (`/dataset`, `/project`, `/paper`) and `organization.index` (`/organization`) with a 302 to the matching tab. It keeps `q`, `page`, `ext_bbox`, the Browse facets and a known sort; renames the stock Projects page's `vocab_rewi_taxa` / `vocab_rewi_states` to `rewi_taxa` / `rewi_states`; drops `dataset_type` silently; and drops anything else (`groups`, `license_id`, `fq`, unknown sorts) with a one-time notice ("Some filters from the old link are not available here", GET only). The target is always `/search`. The redirect is sent `Cache-Control: private` because the notice lives in the session. Record pages, forms, organization profiles, the API and DCAT are untouched. Setting the option to `false` brings the stock pages back with no code change (`ckan.search.show_all_types = false` keeps each to its own type).
- **Internal links** go to Browse directly rather than through the redirect: record and organization breadcrumbs (`research/templates/package/base.html`, `organization/read_base.html`), tag links (`snippets/tag_list.html`), the home page and the project-join pages. An organization's Datasets tab stays CKAN's in-organization list (its members need the private records and Access filter there), without the Groups filter, under a link to the same records on Browse.
- **Indexing.** In `before_dataset_index`, `rewi_schemas` and `rewi_research` write top-level index keys:
  - `rewi_access_tier`, `rewi_package_type`, `rewi_package_validation_status`;
  - `rewi_taxa` (list), `rewi_states` (list), indexed one term per value as `vocab_rewi_taxa` / `vocab_rewi_states` (the stock schema's catch-all field holds one string per key; `rewi_search` maps the public facet names to these keys and back);
  - `research_project`, `research_projects` (list);
  - `year`, `paper_doi`;
  - authors appended to `text`.
- **Filters.** Every filter group in a search sidebar is a collapsible `<details>` (rewi_theme's `snippets/facet_list.html`), open when one of its values is in use. **Taxa** is a checklist: checked taxa match records carrying any of them (OR); other facets, and several values of one facet, narrow the search (AND). Its counts come from one extra rows=0 search without the taxa filter, so unchecked taxa stay listed.
- **API.** `GET /api/3/action/package_search?fq=dataset_type:(dataset OR project OR paper)`. A thin `rewi_search` action returns the same results with the type facets.

---

## 9. DCAT publishing, harvesting and crosswalk

*Requirements:* [R14](requirements.md#r14 "DCAT harvesting and crosswalk") (dCAT harvesting and crosswalk).

**Publishing:**
- `ckanext.dcat.rdf.profiles = dcat_us_3 rewi_dcat`
- `ckanext.dcat.base_uri = https://<portal-domain>`
- `ckanext.dcat.enable_content_negotiation = true`
- **`ckanext.dcat.structured_data.profiles = schemaorg`** (the correct key in dcat 2.4.4)
- Endpoints: `/catalog.{ttl,jsonld,rdf,xml}`, `/dataset/<id>.{ttl,jsonld,rdf}`, and schema.org JSON-LD in each dataset page through `structured_data`.

**`rewi_dcat` profile** (`ckanext/rewi_schemas/dcat/profiles.py`, entry point group `ckan.rdf.profiles`, subclass of `RDFProfile`, layered after `dcat_us_3`). It is generated from the single source `ckanext/rewi_schemas/dcat/crosswalk.yaml`:

| REWI field | RDF |
|---|---|
| `rewi_access_tier` public / meta_only | `dct:accessRights` = EU access-right `PUBLIC` / `RESTRICTED`; DCAT-US access level `public` / `restricted public` *(verify the property name in dcat 2.4.4's `dcat_us_3`)*. Private datasets are never emitted. |
| `rewi_package_type` | `dct:conformsTo` = the manifest's `conforms_to` |
| `research_project` | `dct:isPartOf` → project URI |
| paper `related_datasets` | `dct:isReferencedBy` on the dataset; papers are typed `schema:ScholarlyArticle` |
| `doi` | `adms:identifier` |
| `spatial` (generalised), `rewi_states` | `dct:spatial` |
| `temporal_*` | `dct:temporal` |
| `rewi_taxa` | `dcat:keyword` |
| `rewi_package_validation_status` | `dqv:hasQualityAnnotation` |
| resource URL for non-public data | `dcat:accessURL` = landing or request page; no `downloadURL` |

**Harvesting:**
- Plugins: `harvest`, `dcat_rdf_harvester`, `dcat_json_harvester` (DCAT-US `data.json`).
- Consumers run in `harvest-gather` and `harvest-fetch`. `ckan-cron` runs `ckan harvester run` every 15 minutes.
- Each source is owned by a sysadmin-created org named "Harvested – <source>".
- `IDCATRDFHarvester.before_create`, `before_update` and `after_parsing` in `rewi_dcat` set:
  - `rewi_access_tier = public` (metadata);
  - `rewi_package_type = unvalidated`;
  - `rewi_harvest_source`;
  - `rewi_states` from `dct:spatial`, and taxa from keywords;
  - defaults for required fields.
- Harvested resources are link-only and never promoted ([R10](requirements.md#r10 "Unvalidated data stay as files")). The [R9](requirements.md#r9 "Warn that non-package data are unvalidated") warning shows the harvested variant.
- **Licence handling.** Harvested `public` records keep the **source licence**: the tier licence rule is enforced only for user-created datasets (`rewi_tier_license` is skipped when `rewi_harvest_source` is set). We republish only metadata, never the source's data.
- **Phase 2 (not in v1):** a harvest-source `config` key `rewi_package_type` that downloads remote resources into the normal validation pipeline.

**Crosswalk:**
- `lineage.external_identifier` (DOI, `dct:identifier`, harvest GUID) supports de-duplication. The `rewi_crosswalk_show` action lists matches between harvested records and local datasets or papers.
- `docs/developer/dcat-crosswalk.md` is generated from `crosswalk.yaml` (REWI ↔ DCAT-US 3 ↔ DCAT-AP 3 ↔ schema.org).
- A CI round-trip test exports, harvests into a test instance and diffs the result.

---

## 10. Visualisations and apps

*Requirements:* [R15](requirements.md#r15 "US coverage maps") (uS coverage maps); [R23](requirements.md#r23 "Organization dashboard") (organization dashboard); [R24](requirements.md#r24 "Public statistics") (public statistics); [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") (dashboards and a simulation app for signed-in users); [R29](requirements.md#r29 "Room for new visualizations and apps") (room for new visualizations and apps).

### 10.1 Rendering

- Pages are server-rendered Jinja. Leaflet 1.9.4 and Vega-Lite/vega-embed are vendored as webassets, pinned exactly at build time; no CDN.
- Data comes from JSON actions over `mart.*`, read as `wh_mart` and cached in Redis for 10 minutes.
- The bundled US states and counties GeoJSON is Census cartographic 1:20m.
- The marts are SQL files in `ckanext/rewi_schemas/insights/marts/*.sql`. `ckan rewi-insights refresh-marts [--recreate]` applies them idempotently, outside alembic.

### 10.2 Marts and tier rules

| Mart | Tiers included | Audience |
|---|---|---|
| `mart.coverage_state` (datasets, projects, facilities, deployments per state by package type and technology) | **Metadata counts** from `public` and `meta_only` (`catalog.package` with generalised geometry). **Measures** (deployment-days, species) from `public` only. | Anyone: coverage map ([R15](requirements.md#r15 "US coverage maps")) |
| `mart.coverage_hex50k` (`ST_HexagonGrid(50000)` in EPSG:5070, presence only) | `public` and `meta_only` metadata, using `geom_public` and the generalised `spatial` | Anyone: coverage map ([R15](requirements.md#r15 "US coverage maps")) |
| `mart.public_stats` (datasets by tier, type and validation state; orgs, projects, papers; states covered; species detected and trap-days; GPS fixes) | Species, trap-days and fixes from `public` rows only | Anyone: public statistics and the home page ([R24](requirements.md#r24 "Public statistics")) |
| `mart.state_summary_registered` (state × package type × technology, with the 5/3 rule) | Contributed datasets that are not under embargo and have a current load (`catalog.v_warehouse_package`, §6.7), any tier | Signed-in users: pooled dashboards ([R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users")) |
| `mart.species_by_region_registered` (BCR or state × species, with the 5/3 rule) | Same | Signed-in users: pooled dashboards ([R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users")) |
| `mart.org_load_status(org_id)` (with contribution and embargo: `catalog.is_embargoed`, `catalog.loadable`), `mart.org_row_counts(org_id)` (SECURITY DEFINER) | That org | Its members: org dashboard ([R23](requirements.md#r23 "Organization dashboard")); CKAN checks membership first |
| `mart.project_effort` | Same; the `public_*` columns from `public` datasets only | Project page |
| `mart.sim_training_set` (deployment × species detections per camera-day, joined to facility characteristics, latest operations and covariates) | Same | `wh_trainer` |

The 5/3 suppression rule. A study is a research project, or the dataset when it has no project.

```sql
CREATE MATERIALIZED VIEW mart.state_summary_registered AS
SELECT s.state_fips, s.name AS state, p.package_type, p.technology,
       count(DISTINCT p.study_id)     AS n_studies,
       count(DISTINCT p.owner_org_id) AS n_owners,
       sum(e.effort_days)             AS camera_days
FROM catalog.package p
JOIN catalog.v_warehouse_package w ON w.package_id = p.id  -- contributed, not embargoed, loaded
JOIN LATERAL unnest(p.state_fips) AS sf(state_fips) ON true
JOIN core.us_state s USING (state_fips)
LEFT JOIN mart.package_effort e USING (package_id)
GROUP BY 1,2,3,4
HAVING count(DISTINCT p.study_id) >= 5        -- rewi.insights.min_studies
   AND count(DISTINCT p.owner_org_id) >= 3;   -- rewi.insights.min_owners
```

- **Secondary suppression.** National and regional totals are computed only from the released rows of the same view. No parent total sits next to suppressed children. No drill-down is offered where a suppressed cell could be recovered by subtraction.
- **Display.** Suppressed states are drawn hatched and labelled "Fewer than 5 studies from 3 owners".
- **Config.** The thresholds are `rewi.insights.min_studies = 5` and `rewi.insights.min_owners = 3`. The SQL is templated from these at `--recreate`.

### 10.3 Pages (`rewi_insights`)

| Page | Endpoint | Auth |
|---|---|---|
| US coverage map ([R15](requirements.md#r15 "US coverage maps")) | `/insights/coverage`, data `/api/3/action/rewi_stats_coverage` | Anonymous |
| Public statistics ([R24](requirements.md#r24 "Public statistics")) | `/insights` + home-page stat cards, `rewi_stats_public` | Anonymous |
| Logged-in dashboards ([R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users")) | `/insights/explore`, `rewi_stats_registered` | Logged in |
| Org dashboard ([R23](requirements.md#r23 "Organization dashboard")) | `/organization/<id>/dashboard`, `rewi_org_dashboard`; `POST /organization/<id>/dashboard/contribute` | Org member in any role, or sysadmin; contributing: Administrator, Data Manager or sysadmin |
| Warehouse facility dossier ([R3](requirements.md#r3 "A database for CKAN and a cumulative database")) | `/ckan-admin/warehouse/facility/<code>` | Sysadmin |

**The org dashboard shows:**
- datasets by tier, type, resource validation and package validation, with links to failing reports;
- Warehouse load status (`mart.org_load_status`) and unresolved facility keys;
- pending membership and access requests, and active grants with their expiries;
- downloads per month by tier and channel, and the top downloaded resources (`rewi_download_stats`, provided by `rewi_access` from `rewi_download_event`);
- page views from `tracking_summary` (`ckan tracking update` runs nightly);
- a count of distinct downloading users (names are not shown to Viewers);
- recent activity;
- a CSV export;
- an **Evidence Warehouse contribution** panel after Datasets (§6.7; `dashboard.contribution_panel`, one classifier `contribution_state`): counts of datasets in the Warehouse, valid but not contributed, contributed but waiting, and under embargo; the valid datasets not contributed, with a Contribute action (`POST /organization/<id>/dashboard/contribute`, CSRF-protected, Administrators, Data Managers and sysadmins only, after the consent dialog; `package_patch` as the user, the outcome reported per dataset); the waiting datasets with their reason (embargoed, validation failed or pending, loading, load failed, queued) and a link to fix it; and the embargoes with end date, days left, whether the dataset will load when it ends, "ending soon" within `rewi.access.embargo_reminder_days`, the optional reason and an Edit link. Viewers see it read-only. Counts and lists come from the dashboard's own search as the caller (CKAN's `package_search` has no `facet.query`, so an organization with more datasets than `rewi.insights.dashboard_max_datasets` gets one `rows=0` search per count); "in the Warehouse" comes from `mart.org_load_status`, which also returns `embargo_until`, `contributed`, `embargoed`, `loadable` and `in_warehouse`, so the load table says "Not contributed", "Embargoed until <date>" or "Withdrawn" rather than "Not loaded". The CSV adds `contributed`, `embargo_until` and `warehouse_state`;
- a **Warehouse access grants** panel, for every member: the outside analysts' grants in force that cover the organization's data (§6.7), with analyst, institution, purpose, scope and dates (`rewi_warehouse_grant_list` with `org_id`).

### 10.4 App hosting and extensibility

*Requirements:* [R29](requirements.md#r29 "Room for new visualizations and apps") (room for new visualizations and apps).

Apps can be added in three ways:

1. **Insight pages.** A plugin implements `IRewiInsight.rewi_insights() -> [{slug, title, blueprint, access: public|logged_in|org_member, icon}]`. The page appears on `/insights/apps` and in the header "Explore" menu.
2. **Container apps** (Shiny, Dash, Streamlit, static). Add an entry to `apps/registry.yaml`:

   ```yaml
   - slug: solar-camtrap-sim
     title: Solar facility camera-trap simulator
     description: ...
     upstream: app-solar-sim:3838
     audience: logged_in        # public | logged_in | org_member
     db_role: wh_app            # none | wh_app
     thumbnail: solar-sim.png
     healthcheck: /healthz
     docs: docs/user/simulation.md
   ```

   `apps/tools/gen_caddy.py` generates `apps/generated/apps.caddy`, which is mounted into the proxy and imported by `deploy/caddy/Caddyfile`. `rewi_apps` renders the `/apps` gallery and serves `GET /rewi/app-auth/<slug>`. It reads the CKAN session and returns:
   - 200 with `X-Rewi-User-Id`, `X-Rewi-User-Name` and `X-Rewi-Sysadmin`;
   - 401, which Caddy turns into a redirect to `/user/login?came_from=`;
   - 403.

   A starter lives in `apps/_template/`.
3. **Resource views.** `IResourceView` plugins, such as `camtrap_deployments_map`, gated by E8.

**App contract:**
- serve under `/apps/<slug>/`;
- trust only Caddy-injected headers;
- read the Warehouse only as `wh_app` (aggregates, sim and covariates) or through the public CKAN API;
- link `/rewi/tokens.css` for styling.

### 10.5 spatcovext → R package `rewicov`

- **Package.** `apps/spatcovext` becomes an installable R package named `rewicov`, with `DESCRIPTION`, `NAMESPACE` and `R/` holding `extraction-logic.R` and the modules. The existing Shiny app moves to `inst/app` and calls `library(rewicov)`. The existing tests move to `tests/testthat`; network tests are skipped unless `REWICOV_NETWORK_TESTS=true`.
- **Cleanup.** The hard-coded Windows OneDrive path in `src/setup.R` is removed. The cache directory comes from `REWICOV_CACHE_DIR` (default `/cache`).
- **Functions reused unchanged:** `ingest_features`, `generate_buffers(scales=c(400,1600,3000,12000), target_crs=5070)`, `fetch_raster_snippet(..., "landcover", nlcd_year=2021L)`, `extract_nlcd_area_covariates`, `extract_nlcd_dominant`, `extract_dem_covariates`, `extract_climate_covariates`, `extract_proximity_covariates`, `fetch_waterbody_features`, `extract_hydro_area_covariates`, `extract_region_covariates`, `pivot_results_wide`.
- **Land cover:** use **NLCD** for the US, because CEC only covers about 41.7°N and north.
- **Out of scope for v1:** `extract_ridge_valley`, which is a placeholder returning NA.
- **Palette.** The `ui.R` palette (`#005f73`, `#ee9b00`, `#0a9396`) is replaced with the REWI tokens, keeping `#425563`.

### 10.6 Solar camera-trap simulation

*Requirements:* [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") (dashboards and a simulation app for signed-in users).

The app lives in `apps/solar-camtrap-sim`.

**Question:** "If I place a solar facility in region X with building and management Y in landscape Z, what wildlife would camera traps detect?"

**Inputs:**
- **X (region):** pick a state, BCR or EPA L3 ecoregion, or click or draw on a Leaflet map. `extract_region_covariates` fills in the region.
- **Y (build and management):** capacity_mw, footprint_ha, panel_mount, panel_height_min_m, row_spacing_m, fence_type, wildlife_permeable_fence, vegetation_cover, vegetation management (mow / graze / herbicide / pollinator / none) and lighting. The vocabulary is shared with `facility.characteristics` and `operations.schedule`.
- **Z (landscape):** `rewicov` covariates at 400, 1600, 3000 and 12000 m around the drawn footprint. A point is buffered to a polygon of the stated footprint area first. Results are cached by geometry hash on the app's `/cache` volume, because `wh_app` is read-only. The batch job, not the app, writes `covariates.cache_index`. The user can also pick a precomputed landscape archetype.

**Model (offline):**
- `apps/jobs/covariates_refresh.R` runs nightly in `r-batch` as `wh_trainer`. It computes covariates for new training deployments and facilities.
- `apps/jobs/fit_sim_model.R` runs weekly as `wh_trainer` on `mart.sim_training_set`. It fits per-species negative-binomial GLMMs of detections per camera-day (random effect for study). Multi-species occupancy, e.g. spOccupancy, is a later upgrade.
- Output goes to `sim.model_run` (`run_id`, `fitted_at`, `n_studies`, `n_owners`, `n_deployments`, `training_hash`, metrics, `artifact_path` under the `models` volume) and to `sim.model_species` (species, n_studies, n_owners, released bool).

**Output to the user:**
- expected detections per 100 camera-days for each species, with 80% intervals;
- a comparison with "no facility" and with alternative management;
- an **extrapolation flag**, shown when the Mahalanobis distance of the inputs exceeds the 95th percentile of the training data;
- a caveats panel and a model card page;
- a CSV download.

**Disclosure control:**
- A species is shown only when `released = true`, meaning its training data covers at least 5 studies from at least 3 owners (the same rule as §10.2).
- Training uses only `public` data and data with `allow_aggregate_use`.
- The app connects as `wh_app`, so it can read `sim.*` and `covariates.*` but not fact tables.

The app is hosted at `/apps/solar-camtrap-sim/` (`audience: logged_in`). `app-spatcovext` is optionally hosted at `/apps/covariates/`.

---

## 11. Styling: `rewi_theme`

*Requirements:* [R7](requirements.md#r7 "rewi.org styling") (rewi.org styling).

**Plugin hooks:**
- `IConfigurer`: `add_template_directory('theme/templates')`, `add_public_directory('theme/public')`, `add_resource('theme/assets', 'rewi_theme')`.
- `ITemplateHelpers`: `rewi_tier_badge`, `rewi_type_badge`, `rewi_nav_items`.

**Tokens** (`theme/assets/css/tokens.css`, also served at `/rewi/tokens.css` for apps):

| Token | Value |
|---|---|
| `--rewi-navy` | `#33394c` |
| `--rewi-navy-text` | `#32394e` |
| `--rewi-navy-deep` | `#394153` |
| `--rewi-orange` | `#dd7527` |
| `--rewi-orange-text` | `#a95510` (5.26:1 on white, 4.94:1 on `#f7f8f8`) |
| `--rewi-slate` | `#5c6f7c` |
| `--rewi-slate-logo` | `#435664` |
| `--rewi-slate-alt` | `#425563` |
| `--rewi-off-white` | `#f7f8f8` |
| `--rewi-panel-light` | `#e7eaeb` |
| `--rewi-border` | `#adb7bd` |
| `--rewi-divider` | `#d6dbde` |
| `--rewi-focus` | `#1565c0` |
| `--rewi-hero-overlay` | `rgba(13,56,101,.4)` |
| `--rewi-radius` | `0` |
| `--rewi-shadow-card` | `0 2px 7px 3px rgba(92,111,124,.15)` |
| Weights | 300 (headings, body) and 700 (labels, nav, buttons) |

Bootstrap 5 mapping: `--bs-primary:#dd7527; --bs-body-color:#32394e; --bs-link-color:#a95510; --bs-border-radius:0; --bs-body-font-family:var(--rewi-font)`.

**Fonts:**
- REWI's Typekit kit `ojg7ehg` (URW Form and URW Form Condensed, 300/700) once REWI adds the portal domain to the kit.
- Fallback: self-hosted Barlow and Barlow Condensed (OFL) in `theme/public/fonts/`.

**Accessibility fixes** (the judges corrected the earlier navy-on-orange idea, which is 3.63:1 and fails AA for normal text):
- Small links and body text use `--rewi-orange-text #a95510` and are underlined in body copy.
- **Primary buttons** keep the `#dd7527` fill with white labels at **≥ 18.66 px (14 pt) bold uppercase**, which counts as WCAG "large text" where 3:1 suffices (measured 3.16:1).
- **Small buttons** (`.btn-sm`) use a `#a95510` fill with white text (5.26:1).
- `#dd7527` stays for accent bars and the 5 px left borders.
- Navy on white is 11.5:1.

**Template overrides:**
- **`header.html`** blocks:
  - `header_wrapper`: the `site-header` structure, with the light fixed bar by default, one row from 1024 px (the nav takes a second row only where translated labels do not fit);
  - `header_logo`: `https://rewi.org/wp-content/uploads/2022/01/rewi-logo.svg`, alt "REWI";
  - `header_site_navigation_tabs`: Browse (a plain link to `/search`, §8; `aria-current="page"` there and `"true"` on the record and organization pages it lists), Explore (insights and apps), About, Contribute data (a dropdown like Explore: "Create a research project" and "Add a dataset", each through the login form for visitors; "Add a dataset" is the footer button's target);
  - `header_site_search`: search to `/search` (labelled "Search datasets, projects, papers and organizations"), always shown: from 1024 px on the same row of the 90 px bar as the nav, left of it (16 px text, a magnifying-glass submit button; the field shrinks before the nav does); below that at the top of the mobile panel, where its font size scales with the window. It has the home search's placeholder;
  - `header_account`: the account slot: "Log in" for visitors; for logged-in users a "Logged in: NAME" dropdown (Dashboard, My profile, Profile settings, Sysadmin settings for sysadmins, Log out).
- **`footer.html`:**
  - CTA band: two statements, each with its button. "Contribute data" opens the new-dataset form for users who can create datasets and the uploading guide for everyone else; "See our other work and our mission" links to rewi.org. Stacked on phones, side by side from 768 px;
  - navy site-info band with the address and two-column links, plus API docs, Access terms, Docs and Contact;
  - copyright strip with "Powered by CKAN".
- **`home/index.html`:** a photo hero with the scrim, an overlapping card (−120 px) holding the unified search, and stat cards from `rewi_stats_public`, followed by a "More statistics and maps" button to `/insights`; then the three most recently published datasets the visitor can see beside the "About the portal" block (`theme/content/about.md`: a short introduction, then the frequently asked questions, collapsed; anchors `#about`, the target of the header's About link, and `#faq`), and a one-row, continuously scrolling "Contributing Organizations" logo strip (organizations with at least one Public dataset) right above the footer.
- **`package/snippets/package_item.html`:** news-item card style with tier, type and validation badges.
- **`package/new.html`** links the uploading guide (new tab) above the Create Dataset form; **`user/login.html`** and **`user/snippets/login_form.html`** say "Log in", **`user/edit.html`** "Profile settings" and **`user/dashboard.html`** "Dashboard", matching the header's labels; **`user/read_base.html`** names the profile page's action "Profile settings" and **`admin/base.html`** titles the sysadmin pages "Sysadmin settings".
- **`package/resource_read.html`** keeps the resource page sidebar to the resource list; **`user/logout.html`** gives the logged-out page its "Home / Logged out" breadcrumb; **`organization/confirm_delete.html`** and **`group/confirm_delete.html`** make Cancel a link to the edit page, because CKAN's Cancel submitted the delete form.
- **Buttons:** square corners, a 5 px coloured left border and a slide-fill hover.
- **No static pages.** The About text and the FAQ are one Markdown file, `theme/content/about.md`, shown on the home page and included in the documentation, so each text has one source and changes only with a deploy. The access terms are the documentation's `access-terms/` section. The retired ckanext-pages addresses (`/pages/about`, `/pages/tiers`, `/pages/getting-started`) redirect permanently (`theme/views.py`).

`organization/members.html` and `member_new.html` belong to `rewi_access`, not the theme.

**Shiny:** apps use `bslib::bs_theme()` built from the same tokens.

**Moving to 2.12:** add the CSRF snippet everywhere (already required by E12) and move search overrides into `package/snippets/search_results.html`.

---

## 12. Operations

### 12.1 Host

- Ubuntu 24.04 LTS; ufw allows only 22, 80 and 443; SSH keys only; unattended-upgrades.
- Docker `json-file` logs capped at `max-size=20m, max-file=5`.
- No Postgres, Solr or Redis ports published.

### 12.2 Backups

A host systemd timer runs nightly at 02:00. It runs:
- `pg_dump -Fc` of `ckan`, `datastore` and `rewi_evidence`;
- `pg_dumpall --globals-only`;
- `restic backup` of the dumps, the `ckan_storage` volume, the `models` volume and the encrypted `.env`, to S3-compatible object storage with object lock.

Retention is 30 daily, 12 weekly and 12 monthly snapshots. Solr is not backed up; rebuild it with `ckan search-index rebuild`. Targets: **RPO 24 h, RTO 4 h**. `deploy/bin/restore-test.sh` runs every quarter on staging and pings healthchecks.io.

### 12.3 Cron

`deploy/cron/crontab` runs inside `ckan-cron`:

| Schedule | Command |
|---|---|
| `*/15 * * * *` | `ckan harvester run` |
| `10 0 * * *` | `ckan rewi-access lift-embargoes` (embargoes end at 00:00 UTC, §6.7) |
| `0 1 * * *` | `ckan tracking update` |
| `30 1 * * *` | `ckan rewi-access expire` |
| `40 1 * * *` | `ckan rewi-warehouse analyst-logins sync` (outside analysts' logins, grants and extracts, §6.7) |
| `45 1 * * *` | `ckan rewi-access reconcile-activity` |
| `15 2 * * *` | `ckan rewi-doi sync` (no-op while DOI minting is off, §7.4) |
| `0 3 * * *` | `ckan rewi-insights refresh-marts` |
| `30 3 * * *` | `ckan rewi-warehouse prune-archive` |
| `0 4 * * *` | `ckan rewi-warehouse sync-catalog --full` |

Host systemd timers handle the transient containers: the nightly `backup`, the nightly `r-batch covariates_refresh.R` and the weekly `r-batch fit_sim_model.R`. Every job pings healthchecks.io.

### 12.4 Monitoring

- External uptime checks (free tier) on `/api/3/action/status_show`, `/apps/*/healthz` and the TLS expiry date.
- A disk-usage alert above 80%.
- Sentry free tier is optional.

### 12.5 Upgrades

- Renovate opens PRs for image tags and digests and for the git SHAs.
- Monthly, apply CKAN 2.11.x patches: on staging first, then `ckan db upgrade`, `ckan db upgrade -p rewi_access`, `ckan db upgrade -p rewi_schemas` and `ckan rewi-warehouse upgrade`.
- Make targets: `make up`, `make down`, `make backup`, `make restore`, `make upgrade`, `make seed`, `make test`.

---

## 13. Hosting and cost

*Requirements:* [R30](requirements.md#r30 "Hosting under $10,000 a year") (hosting under $10,000 a year).

**Shape:** one production VM running Docker Compose, plus a small staging VM, plus object storage for backups.

| Component | Memory limit |
|---|---|
| db | 4.0 GB |
| solr | 1.5 GB |
| ckan | 1.5 GB |
| two workers | 2.5 GB |
| cron and harvest | 1.0 GB |
| redis | 0.25 GB |
| two Shiny apps | 4.0 GB |
| r-batch (transient) | 4.0 GB |
| OS and page cache | about 3 GB |

That is about 22 GB at peak. **Use 32 GB.** 16 GB is workable at launch if `app-spatcovext` is off and Shiny is limited to one app.

| Item | Option A: AWS Lightsail (prices checked 2026-10-14) | Option B: budget host *(unverified; re-price before purchase)* |
|---|---|---|
| Production VM, 8 vCPU / 32 GB | $164/mo → $1,968/yr | Hetzner CCX33-class, about $70–100/mo → $840–1,200/yr |
| Block storage, 256 GB (filestore, archive, PG growth) | $25.60/mo → $307/yr | about $15–25/mo → $180–300/yr |
| Off-site backup storage (restic, about 250 GB to 1 TB, object lock) | $5–15/mo → $60–180/yr | B2 or Wasabi, $6–15/mo → $72–180/yr |
| Staging VM (4 GB) | $24/mo → $288/yr | about $10/mo → $120/yr |
| Transactional email, DNS/domain, monitoring (free tiers) | about $10/mo → $120/yr | about $10/mo → $120/yr |
| **Infrastructure subtotal** | **about $2,750/yr** | **about $1,350–1,900/yr** |
| Contracted maintenance (patches, upgrades, restore drills): 40–50 h at about $120/h | $4,800–6,000 | $4,800–6,000 |
| **All-in** | **about $7,500–8,750/yr** | **about $6,150–7,900/yr** |

**Cost controls:**
- one Postgres cluster;
- Solr heap capped at 1 GB;
- Redis instead of RabbitMQ;
- no DataPusher+ (it needs `qsv`);
- no BI server;
- camera-trap media are not hosted (Camtrap `filePath` links to the uploader's storage);
- `ckan.max_resource_size = 1024` MB;
- R jobs run in transient containers;
- covariates are precomputed and cached;
- the archive keeps only two loads per package.

---

## 14. Documentation

*Requirements:* [R31](requirements.md#r31 "Documentation for four audiences") (documentation for four audiences).

- **Site.** MkDocs Material in `docs/` (`mkdocs.yml` at the repo root), built in CI and served by Caddy at `/docs/`. The portal links to it from the header, the footer and its forms; its About and FAQ pages include the same files as the home page (`theme/content/`).
- **Figures:**
  - Mermaid sources in `docs/diagrams/*.mmd`;
  - annotated screenshots captured by Playwright (`docs/tools/screenshots.py`) against `make seed`, regenerated whenever the theme changes;
  - the Warehouse ERD, generated from the live database by `docs/tools/erd.py` (eralchemy2).

| Audience | Contents | Figures |
|---|---|---|
| Users (`docs/user/`) | Signing up; unified search; the three tiers; requesting access to Restricted Access data; downloading; projects and papers; choosing a package type; reading validation reports; what "unvalidated" means; dashboards; the simulation app and its limits | Tier decision flowchart; request/grant state diagram; annotated search, upload and report screenshots; simulation walkthrough |
| Org Administrators and Data Managers (`docs/admin/`) | Roles; the membership-request queue; adding members; access requests and grants; the org dashboard; changing tiers and Warehouse contribution; resolving facility keys | Role × permission matrix; upload → validate → promote swimlane; dashboard screenshot |
| Maintainers (`docs/maintainer/`) | Compose services; the config reference; migrations; cron; backup and restore runbook; 2.11.x and 2.12 upgrade runbooks; harvest sources; Warehouse rebuild; analyst access; monitoring; incident checklist | Container and network diagram (§2); backup flow; harvest flow |
| Developers (`docs/developer/`) | Repo map; plugin and hook inventory; enforcement points E1–E19; adding a package type (tutorial: `bat_acoustic_v1`); adding an app; the DCAT crosswalk; Warehouse schema and roles; tests | Package-type registration; pipeline sequence (§5.2); download hook sequence; app forward_auth sequence; ERD |

Each package type's `README.md` is rendered into the docs and at `/package-types/<key>`.

---

## 15. Risks and open questions

| # | Risk | Mitigation |
|---|---|---|
| 1 | ckanext-validation compatibility: upstream does not support 2.10 or 2.11, so we rely on the single-maintainer qld fork pinned by SHA. It pins frictionless 5.18.0 and `tableschema`, which are unverified on Python 3.14 and block the move to 2.12. | Stay on 2.11.6; add a CI smoke test for the fork; track PR #121; keep a 2.12 branch in the CI matrix. |
| 2 | A download channel is missed (a new plugin view, a proxy, an API path) | Central `rewi_resource_download`; the middleware wraps by function identity; an e2e **tier matrix** (anonymous / non-member / grantee / expired grantee / Viewer / Data Manager / Administrator × three tiers × every channel E2–E8, E15) must pass before release. |
| 3 | Facility identity resolution and commercial sensitivity | Alias → explicit → spatial matching with `facility_match` provenance; a review queue; `location_confidential` + `geom_public`; `rewi_location_precision`. |
| 4 | Aggregate disclosure (differencing, model leakage) | One mart per audience; totals only from released rows; species released only at 5/3 support; only contributed data are loaded (§6.7), and Public data are always contributed; apps have no row access. |
| 5 | Sparse [R25](requirements.md#r25 "Dashboards and a simulation app for signed-in users") output because contribution is opt-in for Restricted Access and Private data | The org dashboard lists valid datasets not contributed, with a Contribute action (after the consent dialog); the docs explain the benefit; reported coverage counts make sparsity visible; REWI may revisit the default with the client. |
| 6 | Scientific validity of the simulation | Support thresholds, intervals, extrapolation flag, a model card and an "exploratory" label; REWI scientists sign off. |
| 7 | Live network sources in spatcovext (MRLC, 3DEP, CHELSA, NHDPlus) | Disk cache, precompute, archetypes; fail soft with "covariate unavailable". |
| 8 | Single VM is a single point of failure | Nightly off-site backups, quarterly restore drill, a Warehouse that can be rebuilt, staging that mirrors production. |
| 9 | Volume of movement data | Yearly partitions, BRIN indexes, an optional thinning rule in the mapping, storage alerts. |
| 10 | Typekit domain lock | REWI adds the domain to the kit; Barlow fallback in the meantime. |
| 11 | Columns that must be withheld or generalized (`rewi:sensitive`, `rewi:generalize`, e.g. EIA plant codes and exact plot coordinates in `rewi_observational_1_0_0`) would be published as uploaded, because the portal cannot withhold or round single columns | Such types cannot be Public (`rewi_tier_protected_fields`); Restricted Access grantees still receive the raw columns, as for every type. Column withholding and rounding (standards rules P02/P03) lift the restriction. |
| 12 | The REWI portal standards and the portal drift apart, or the portal's frictionless pin (5.18) diverges from the standards' | The standards pin the same frictionless version and their CI checks it; the portal vendors a pinned commit with `SHA256SUMS` and tests the vendored copy; `ckan/tools/vendor_rewi_standards.py` is the only update path. |
| 13 | **Unverified, to check in the first test-container sprint:** CKAN 2.11 on PG17; the caddy, supercronic and restic patch tags; the DCAT-US access-level property in `dcat_us_3`; the 2.12 scheduler and `--no-scheduler` behaviour (taken from the 2.12 changelog); 2.12 file storages for S3; Solr version inside `ckan-solr:2.11-solr9-spatial` | Spike tickets in build-plan component `infra`. |
| 14 | **To do:** REWI Passive Acoustic data (`rewi_passive_acoustic_1_0_0`) and REWI Camera Trap data (`rewi_camera_trap_1_0_0`) are validated and stored but not loaded into the Warehouse, so they reach no dossier, mart or app | Loading them is planned as separate work. Acoustic may need Warehouse design changes: an acoustic schema, and effort in detector-nights from `deployments` alongside the existing effort views. Camera Trap extends the `camtrap` schema with sampling location, site and facility links, and needs the derived final answer per image or event (standards rule CT14). Until then the types have no `warehouse:` block. |

**Questions for the client:**
1. Does "CC-A" mean CC BY 4.0? Is CC0 also acceptable? **Decided 2026-12-08:** Public data use CC BY 4.0 (the default) or CC0 (`rewi.access.public_license_ids`). **Superseded 2026-12-11:** each tier has exactly one licence, set from the tier: Public `cc-by-sa` (CC BY-SA 4.0), Restricted Access `rewi-restricted-grant` (owner-managed), Private `rewi-hidden`. CC BY 4.0 and CC0 are no longer offered for datasets; papers and harvested records keep their source licence.
2. Is a "study" a research project (our default) or a dataset? **Decided 2026-12-08:** a research project; a dataset in no project is its own study.
3. Should Restricted Access data feed aggregates by default (opt-out) instead of opt-in? **Decided 2026-12-08:** opt-in, for Restricted Access and Private data. **Superseded 2026-12-11:** pooling follows the licence: Public always, Restricted Access only if the owner opts in, Private never (to pool, choose Restricted Access and opt in). **Superseded 2026-12-14:** contribution to the Evidence Warehouse is a consent separate from the licence, open to every tier and off by default for Restricted Access and Private; only contributed data are loaded; REWI may grant outside analysts Warehouse access, notifying the contributing organizations; owners may embargo files and contribution until a date; Private datasets cannot join research projects (§6.7). The 5/3 thresholds are unchanged.
4. Should the existing reference library be bulk-imported as papers? *Open.*

---

## 16. CKAN 2.12 upgrade checklist (deferred)

1. Confirm ckanext-validation PR #121 has merged and the stack passes on Python 3.14 (frictionless ≥ 5.19; check `tableschema`).
2. Run `ckan db upgrade`, then `ckan datastore set-permissions`.
3. Add the CSRF snippet to all forms. The `ignore_extensions` option is removed in 2.12, and our forms already follow E12.
4. Apply the search-template split: move overrides into `package/snippets/search_results.html`.
5. Workers: pass `--no-scheduler` to every worker except one, and consider moving `ckan-cron` jobs to the scheduler *(verify)*.
6. Restrict `activity_delete` and `ckan clean activities` (§5.4). CKAN 2.11 has neither, so nothing guards them yet: add a `@toolkit.chained_auth_function` on `activity_delete` in `ext/access/auth.py` that denies unless `rewi.governance.allow_activity_purge` (already declared, default false) is true and the user is a sysadmin.
7. Optionally adopt 2.12 file storages with S3 presigned URLs *(verify)*.
8. Browse (§8) leans on core details; recheck each: the endpoint names `dataset.search`, `project.search`, `paper.search`, `organization.index` (a test asserts them); the block order of `snippets/search_form.html` (`search_input`, `search_sortby`, `search_title`, `search_facets`), since the tabs sit in `search_title`; the copied core markup in `search_facets`, `page.html`'s `flash_inner`, `package/base.html`'s and `organization/read_base.html`'s `breadcrumb_content` and `snippets/tag_list.html`; `organization/read.html`'s `groups_search_form`; `organization_list`'s `include_*` flags, its 25/1000 limits and the `ValidationError` it raises for a bad sort; and the `__no_cache__` flag that makes a redirect `private`.

---

## 17. What changed from the three candidate designs, and why

| Change | Source / judge finding |
|---|---|
| Removed `run_on_*_sync` keys; async keys only, plus `set_create_mode` | All three judges: the sync keys do not exist in the fork |
| Separate containers for harvest consumers and cron; no supervisord | supervisord is absent from ckan-base 2.11 |
| Caddy 2.10 instead of nginx 1.27 (an old mainline release) | ops-cost graft; nginx tag error |
| Plain `shiny::runApp` instead of Shiny Server OSS | warehouse-first; Shiny Server OSS does not pass request headers |
| Apps never read fact rows; `wh_trainer` reads a mart; FORCE RLS | Fixes the ckan-native Restricted Access leak and its wh_app contradiction |
| Public species and trap-day counts from Public rows only | warehouse-first; fixes ckan-native's leak of non-public counts into public statistics ([R24](requirements.md#r24 "Public statistics")) |
| Warehouse contribution as a separate consent for every tier; only contributed data loaded; embargo (2026-12-14) | ops-cost and warehouse-first; trade-off stated in §15 |
| Default tier `meta_only`; one licence per tier, CC BY-SA 4.0 for public (2026-12-11); harvested records keep their source licence | Judge 3 (public default risk); ops-cost: harvested licences were unhandled ([R14](requirements.md#r14 "DCAT harvesting and crosswalk")) |
| Ack skipped for harvested records, which still show the warning | Judge 3: harvested records could not pass the unvalidated-data acknowledgement ([R9](requirements.md#r9 "Warn that non-package data are unvalidated")) |
| `rewi_membership_request` queue | ops-cost: no way for organizations to accept members ([R18](requirements.md#r18 "Organizations accept members")) |
| Synchronous activity relabel plus a nightly reconcile | Judges: private activity was briefly exposed after a tier change, and relabelling was fragile ([R12](requirements.md#r12 "Track changes for governance")) |
| Input archive with sha256 and two-load retention | warehouse-first; storage cost capped |
| Deployment-level facility matching with spatial fallback; fan-out-free dossier | ops-cost: an error in the facility query ([R3](requirements.md#r3 "A database for CKAN and a cumulative database")); ckan-native alias-only gap |
| Failure keeps the last good load (no retract) | ops-cost regression finding |
| Projects as dataset types with `rewi_can_link_project` | ckan-native; warehouse-first group-link drop verified |
| `rewi_theme` listed first; `ckanext.dcat.structured_data.profiles` | ops-cost plugin-order and config-key errors |
| Accessible button rule (large bold labels or a `#a95510` fill) | Navy on orange at 3.63:1 fails AA |
| PG17 marked *(verify)* with a PG16 fallback | warehouse-first overclaim |
| Maintenance hours budgeted inside $10k | ops-cost |
| `rewi_location_precision` (default county), `location_confidential` | ops-cost + warehouse-first |
| Datapackage/zip import, type-lock validator, manifest `stats:` block, `CHECK` against unvalidated loads | ops-cost |

---

## 18. Traceability

How the design meets each requirement, [R1](requirements.md#r1 "Three ways to share data") to [R32](requirements.md#r32 "Frictionless data packages, not Trapper"), with its build-plan component and main paths, is recorded under that requirement in [Requirements](requirements.md). Later client decisions that changed what a requirement means are listed there too.
