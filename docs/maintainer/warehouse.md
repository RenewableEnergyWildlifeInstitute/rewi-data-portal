# Evidence Warehouse

## Name and design decision (R3, R4)

The requirements call it the "cumulative database". Here it is the **REWI
Wildlife Evidence Warehouse**, or "the Warehouse": the PostgreSQL database
`rewi_evidence`.

- **Wildlife evidence**, because it holds camera-trap observations,
  movement tracks, survey effort, facility characteristics, operations
  schedules and papers. All of these are evidence about how wildlife and
  renewable energy interact.
- **Warehouse**, because it is a conformed, typed, read-optimised store,
  loaded only from validated packages. Nobody authors data in it. CKAN and
  the archived input files are the system of record, and the Warehouse can
  be rebuilt from them at any time.

**Should it be several databases?** No. The portal uses **one PostgreSQL/PostGIS
cluster with three databases** (`ckan`, `datastore`, `rewi_evidence`),
and the Warehouse is **one database split into domain schemas**:

| Option | Verdict | Why |
|---|---|---|
| Everything in the CKAN database | Rejected | R3 asks for CKAN to have its own database, and analytic tables would put `ckan db upgrade` at risk |
| The CKAN DataStore as the Warehouse | Rejected | One table per file, inferred types, no cross-package keys; it stays the preview store |
| One database per domain | Rejected | R3's central question, "everything for facility X", joins every domain. Postgres cannot join across databases without fragile `postgres_fdw` or dblink. |
| **One cluster; `rewi_evidence` with a schema per domain** | **Chosen** | Cross-domain joins are plain SQL; per-schema grants, migrations and `pg_dump -n`; one memory budget and one backup job (R30) |

If the Warehouse grows past about 200 GB, or competes with CKAN for CPU,
move `rewi_evidence` to its own cluster with a dump and restore. The
application only knows the `rewi.warehouse.*_url` settings.

The schemas and tables are described in
[Warehouse schema](../developer/warehouse-schema.md), with diagrams.

## Roles

Created by `deploy/postgres/initdb/30_evidence.sql`, with their grants
applied by the Warehouse migrations:

| Role | Rights | Used by |
|---|---|---|
| `wh_owner` | Owns all DDL | `ckan rewi-warehouse upgrade` (alembic), mart builds |
| `wh_loader` | DML on `catalog`, `core`, the domain schemas, `lineage`, `staging`, `covariates` | `ckan-worker-evidence` (promotion); the catalog mirror |
| `wh_mart` | `SELECT` on `mart.*` (except `mart.sim_training_set`) and `core.v_facility_public`; `EXECUTE` on `mart.org_*` | CKAN web: insights, org dashboard, autocomplete |
| `wh_dossier` | `EXECUTE` on `core.facility_dossier` and `core.facility_dossier_detail` only | CKAN web: the sysadmin dossier page |
| `wh_app` | `SELECT` on `mart.*` (except the training set), `sim.*`, `covariates.*` and the boundary tables. **No fact tables.** | Shiny apps |
| `wh_trainer` | `SELECT` on `mart.sim_training_set` and `covariates.*`; writes `sim.*` and `covariates.*` | `r-batch` |
| `wh_analyst` (group, no login) | `SELECT` on every schema | Named analysts, through an SSH tunnel |

Every domain fact table has `FORCE ROW LEVEL SECURITY` with only two
policies, one for `wh_loader` and one for `wh_analyst`. A role granted a
fact table by mistake therefore still reads zero rows. Web processes never
hold `wh_analyst` or `wh_owner` credentials for queries.

## Analyst access (R3)

R3's "superuser query", such as everything about one facility across every
domain, is done by **named analysts** with read access to every schema.

```sh
# Create a login (the password is printed once)
deploy/bin/add-analyst.sh jdoe --valid-until 2027-06-30
deploy/bin/add-analyst.sh --list
deploy/bin/add-analyst.sh --revoke jdoe
```

This creates `wha_jdoe`, a member of `wh_analyst`. Postgres has no
published port, so the analyst connects through an SSH tunnel to the `db`
container's address on the Docker network:

```sh
# On the server: the db container's address
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' rewi-db-1

# On the analyst's machine
ssh -N -L 15432:<db-address>:5432 analyst@data.rewi.org
psql "postgresql://wha_jdoe@localhost:15432/rewi_evidence"
```

DBeaver or any other client works the same way through the tunnel. The
analyst's account on the server needs no shell (`ssh -N`).

The canonical cross-domain question is a function:

```sql
SELECT * FROM core.facility_dossier(
  (SELECT facility_id FROM core.facility WHERE facility_code = 'SOL-TX-0042'));
-- rows per domain:
SELECT * FROM core.facility_dossier_detail(<facility_id>, 'camtrap_observations');
```

Sysadmins can see the same dossier in the web interface at
`/ckan-admin/warehouse/facility/<facility_code>`, which runs as
`wh_dossier` with a 30-second statement timeout.

![The sysadmin Warehouse page](../assets/screenshots/warehouse-admin.png){ .screenshot }

## Commands

All of these run inside the `ckan` container:
`deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-warehouse <command>`.

| Command | What it does |
|---|---|
| `upgrade [--revision heads]` | Apply the alembic migrations as `wh_owner`. Run automatically on start. |
| `downgrade REVISION` | Revert migrations |
| `status` | Migration revision (says when an upgrade is due), load counts by status, and the row counts of the boundary and facility tables |
| `load-boundaries [--layer L ...] [--file F] [--url U --sha256 H] [--srid N]` | Download (sha256-checked) and load the reference boundaries: states, counties, EPA ecoregions and, when configured, BCR. `--file` and `--url` need exactly one `--layer`. |
| `seed-facilities --uswtdb and/or --uspvdb [--state XX ...] [--file SOURCE PATH ...]` | Register facilities from the USGS wind-turbine and solar databases (public domain). Facilities registered by a REWI package are kept. |
| `promote PACKAGE_ID` | Promote one dataset now, at its current files. It needs a successful package validation of those files. |
| `rebuild [--package ID]` | Replay the latest succeeded load of every package (or one) from the input archive |
| `sync-catalog [--full] [--package ID ...]` | Re-copy CKAN metadata into `catalog.*`. `--full` covers every record and retracts what CKAN no longer has. Runs nightly with `--full`. |
| `prune-archive [--dry-run]` | Keep only the current and the previous archived load per package. Runs nightly. |

## Reference data

After the first start, load the boundaries and, optionally, the public
facility databases:

```sh
ckan rewi-warehouse load-boundaries                 # states, counties, ecoregions
ckan rewi-warehouse seed-facilities --uswtdb --uspvdb   # check the licences first
```

!!! warning "Bird Conservation Regions need a file"
    The NABCI Bird Conservation Region boundaries have **no stable public
    URL**. `core.bcr` stays empty, and the simulator's "Bird Conservation
    Region" choice stays empty with it, until you either:

    - set `rewi.warehouse.bcr_url` **and** `rewi.warehouse.bcr_sha256` in
      `40-warehouse.ini` and run `load-boundaries --layer bcr`; or
    - download the shapefile zip yourself and run
      `ckan rewi-warehouse load-boundaries --layer bcr --file /path/to/bcr.zip`
      (copy the file into the container, or onto the `ckan_storage` volume,
      first).

The Census and EPA URLs and their sha256 are pinned in
`ckanext/rewi_schemas/warehouse/boundaries.py`.

## How data gets in

Only through **promotion** of a validated package (see
[Plugins and hooks](../developer/plugins-and-hooks.md) for the full
sequence). For each successful package validation, `ckan-worker-evidence`:

1. records a `lineage.load_run`;
2. copies every input file to
   `<storage>/evidence_archive/<package_id>/<load_id>/` with its sha256;
3. loads the files into `staging.r<load_id>_<role>`, maps them into the
   domain tables, and resolves facilities, sites and taxa (GBIF backbone);
4. swaps the package's rows in **one transaction**, so readers see either
   the old load or the new one, never a mix;
5. writes the derived states, taxa, dates and extent back to CKAN, and
   refreshes the marts.

A failed load leaves the previous load current. Deleting a dataset retracts
its rows. Unvalidated datasets are never loaded: a `CHECK` constraint on
`lineage.load_run` forbids it. Only a hash record in
`lineage.unvalidated_blob` is kept for them.

## Rebuilding

Because CKAN and the archive are the system of record, the Warehouse can
be rebuilt at any time, for example after a mapping fix. `rebuild` replays
each package's latest succeeded load from its archived input files, so it
does not depend on the files still being in the CKAN filestore:

```sh
ckan rewi-warehouse rebuild --package <dataset-name>   # one dataset
ckan rewi-warehouse rebuild                            # everything
ckan rewi-insights refresh-marts                       # then refresh the marts
```

The archive keeps the current and previous load of each package
(`rewi.warehouse.archive_keep_loads = 2`), which caps its size at about
twice the active data.

## Troubleshooting

| Symptom | Look at |
|---|---|
| A dataset passed validation but was never loaded | `deploy/bin/compose.sh logs ckan-worker-evidence`; the org dashboard's Recent loads; `SELECT * FROM lineage.load_run WHERE package_id = ...` |
| Loads fail with GBIF timeouts | `rewi.warehouse.gbif_timeout`; set `rewi.warehouse.gbif_enabled = false` to load without taxon matching |
| Facilities not matched | [Facility review](../admin/facility-review.md); `lineage.unresolved_facility` |
| A load is stuck in `running` | A worker was killed mid-load (for example by the job timeout, `rewi.warehouse.promote_job_timeout`). Run `ckan rewi-warehouse promote <dataset>` to load it again. |
