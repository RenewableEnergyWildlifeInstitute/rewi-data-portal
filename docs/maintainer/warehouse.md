# Evidence Warehouse

The REWI Wildlife Evidence Warehouse, or "the Warehouse", is the PostgreSQL
database `rewi_evidence`. It holds camera-trap observations, movement
tracks, survey effort, facility characteristics, operations schedules and
papers, loaded only from validated packages. This page describes how data
gets in, the database roles, analyst access, rebuilds and the
`rewi-warehouse` commands.

Commands on this page that start with `ckan` run inside the `ckan`
container, as
`deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini <command>`.

## Databases and schemas

`rewi_evidence` is one of three databases in the portal's PostGIS
cluster, next to `ckan` and `datastore`. Inside it, each domain has its own
schema. The [Warehouse schema](../developer/warehouse-schema.md) page
describes the schemas and tables. The architecture's section on the
[cumulative database](../architecture.md#1-the-cumulative-database)
explains why the Warehouse is one database with a schema per domain.

Nobody edits data in the Warehouse. CKAN and the archived input files are
the system of record, so the Warehouse can be rebuilt from them at any
time.

If the Warehouse grows past about 200 GB, or competes with CKAN for CPU,
move `rewi_evidence` to its own cluster with a dump and restore. CKAN
finds it only through the `rewi.warehouse.*_url` settings, and the apps and
`r-batch` through their connection variables in `deploy/compose.yaml`.

## Promotion

Data gets into the Warehouse only through the promotion of a validated
package that is contributed to the Evidence Warehouse and not under
embargo ([architecture §6.7](../architecture.md#67-evidence-warehouse-contribution-and-embargo)).
Public datasets and facility registers are always contributed; other
datasets only when their owner ticks **Contribute to the Evidence
Warehouse**. After each successful package validation of such a dataset,
`ckan-worker-evidence` does the following:

1. It records a `lineage.load_run`.
2. It copies every input file, with its sha256, to
   `<storage>/evidence_archive/<package_id>/<load_id>/`.
3. It loads the files into `staging.r<load_id>_<role>`, maps them into the
   domain tables, and resolves facilities, sites and taxa. Taxa are matched
   against the GBIF backbone.
4. It swaps the package's rows in one transaction, so that readers see
   either the old load or the new one, never a mix. That transaction first
   checks `catalog.package` again: if the dataset stopped contributing or
   went under embargo while it loaded, nothing is written and the load is
   `refused`.
5. It writes the derived states, taxa, dates and extent back to CKAN, and
   refreshes the marts.

A failed load leaves the previous load current. Deleting a dataset
retracts its rows. When an owner stops contributing a dataset, or puts it
under embargo, the save queues a withdrawal: its rows are deleted, its load
is marked `withdrawn` and the `catalog.package` row stays. A withdrawn
facility register keeps its facilities and their aliases, because other
datasets' rows point at them. Contributing again, or the embargo ending,
promotes the latest valid version. Unvalidated datasets are never loaded, and a `CHECK`
constraint on `lineage.load_run` enforces this. For them, the Warehouse
keeps only a hash record in `lineage.unvalidated_blob`.

The input archive keeps the current and the previous load of each package,
because `rewi.warehouse.archive_keep_loads` is 2. Its size is therefore
about twice the active data. `ckan rewi-warehouse prune-archive` deletes
older loads every night.

## Roles

`deploy/postgres/initdb/30_evidence.sql` creates the roles, and the
Warehouse migrations apply their grants:

| Role | Rights | Used by |
|---|---|---|
| `wh_owner` | Owns all DDL | The alembic migrations of `ckan rewi-warehouse upgrade`, and the mart builds |
| `wh_loader` | DML on `catalog`, `core`, the domain schemas, `lineage`, `staging` and `covariates` | `ckan-worker-evidence` for promotion, and the catalog mirror |
| `wh_mart` | `SELECT` on `mart.*` except `mart.sim_training_set`, and on `core.v_facility_public`. `EXECUTE` on `mart.org_*`. | CKAN web: insights, the organization dashboard and autocomplete |
| `wh_dossier` | `EXECUTE` on `core.facility_dossier` and `core.facility_dossier_detail` only | CKAN web: the sysadmin dossier page |
| `wh_app` | `SELECT` on `mart.*` except the training set, and on `sim.*`, `covariates.*` and the boundary tables. No fact tables. | The Shiny apps |
| `wh_trainer` | `SELECT` on `mart.sim_training_set` and `covariates.*`. Writes `sim.*` and `covariates.*`. | `r-batch` |
| `wh_analyst`, a group with no login | `SELECT` on every schema | Named analysts, through an SSH tunnel |

Every domain fact table has `FORCE ROW LEVEL SECURITY` with only two
policies, one for `wh_loader` and one for `wh_analyst`. A role that is
granted a fact table by mistake therefore still reads zero rows. Web
processes never hold `wh_analyst` or `wh_owner` credentials for queries.

## Loading reference data

After the first start, load the reference boundaries: states, counties,
EPA ecoregions and, when configured, Bird Conservation Regions. You can
also register facilities from the USGS wind-turbine and solar databases,
which are public domain.

```sh
ckan rewi-warehouse load-boundaries                     # states, counties, ecoregions
ckan rewi-warehouse seed-facilities --uswtdb --uspvdb   # optional
```

`load-boundaries` checks the sha256 of each download. The Census and EPA
URLs and their sha256 are pinned in
`ckanext/rewi_schemas/warehouse/boundaries.py`.

!!! note
    The NABCI Bird Conservation Region boundaries have no stable public
    URL. Until you load them, `core.bcr` stays empty, and so does the
    simulator's **Bird Conservation Region** choice. Load them in one of
    two ways:

    - Set `rewi.warehouse.bcr_url` and `rewi.warehouse.bcr_sha256` in
      `40-warehouse.ini`, and run `load-boundaries --layer bcr`.
    - Download the shapefile zip yourself, and copy it into the container
      or onto the `ckan_storage` volume. Then run
      `ckan rewi-warehouse load-boundaries --layer bcr --file /path/to/bcr.zip`.

## Giving analysts access

A named analyst can read every schema, for example to see everything about
one facility across every domain. PostgreSQL has no published port, so the
analyst connects through an SSH tunnel to the `db` container. The analyst
needs an SSH account on the server, with no shell, because `ssh -N` runs no
command.

To give an analyst access:

1. Create the login. The script prints the password once.

    ```sh
    deploy/bin/add-analyst.sh jdoe --valid-until 2027-06-30
    ```

    This creates the role `wha_jdoe`, a member of `wh_analyst`.

2. Find the `db` container's address on the Docker network:

    ```sh
    docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' rewi-db-1
    ```

3. Give the analyst the password and the address. On their own machine,
   the analyst opens the tunnel and connects:

    ```sh
    ssh -N -L 15432:<db-address>:5432 analyst@data.rewi.org
    psql "postgresql://wha_jdoe@localhost:15432/rewi_evidence"
    ```

    DBeaver or any other client works the same way through the tunnel.

To list or revoke analyst logins:

```sh
deploy/bin/add-analyst.sh --list
deploy/bin/add-analyst.sh --revoke jdoe
```

An analyst asks for everything about one facility with the dossier
functions:

```sql
SELECT * FROM core.facility_dossier(
  (SELECT facility_id FROM core.facility WHERE facility_code = 'SOL-TX-0042'));
-- rows per domain:
SELECT * FROM core.facility_dossier_detail(<facility_id>, 'camtrap_observations');
```

Sysadmins see the same dossier in the portal at
`/ckan-admin/warehouse/facility/<facility_code>`. The page runs as
`wh_dossier`, with a 30-second statement timeout.

![The sysadmin Warehouse page](../assets/screenshots/warehouse-admin.png){ .screenshot }

## Outside analysts

Researchers outside REWI get Warehouse access through the portal
([admin guide](../admin/warehouse-access.md),
[their guide](../user/warehouse-access.md)), not with `add-analyst.sh`.
The portal makes their `wha_` logins itself; the maintainers only handle
the SSH tunnel accounts.

**Roles.** Their logins are members of `wh_analyst_ext` only, which reads
the rows of the datasets in the grant's scope (row-security policy
`analyst_ext_read`, scope rows in `catalog.ext_grant_scope`). The logins are
created and dropped by four SECURITY DEFINER functions in the `gatekeeper`
schema, owned by `wh_gatekeeper` (a NOLOGIN role with CREATEROLE) and
executable only by `wh_provisioner`, whose password is
`WH_PROVISIONER_PASSWORD` in `deploy/.env`. Its URL,
`CKAN_REWI_WH_PROVISIONER_URL`, is given only to `ckan-worker-evidence` and
`ckan-cron`; the web container never has it. The functions accept only
`wha_` names and SCRAM verifiers, and refuse to drop any role that is not
solely a member of `wh_analyst_ext`, so staff logins and system roles are
safe. They are defined in `deploy/postgres/initdb/lib/gatekeeper.psql`,
which `db-bootstrap.sh` re-applies with the other roles.

**Tunnel accounts.** When a grant with a database login is approved, set
up an SSH account for the analyst on the host, as for staff above, with
the public key shown on the review page (sysadmins only), and send the
analyst the account name and the `db` address. Use a restricted account:

```sh
sudo adduser --disabled-password --shell /usr/sbin/nologin wha-jdoe
sudo install -d -m 700 -o wha-jdoe /home/wha-jdoe/.ssh
echo 'restrict,port-forwarding,permitopen="<db-address>:5432" ssh-ed25519 AAAA...' \
  | sudo tee /home/wha-jdoe/.ssh/authorized_keys
```

When a grant is revoked or expires, the sysadmins get an email asking to
remove the account (`sudo deluser --remove-home wha-jdoe`). The database
login itself is removed automatically.

**Nightly sync.** `ckan rewi-warehouse analyst-logins sync` (cron 01:40,
health check `HC_URL_WAREHOUSE_ANALYST_LOGINS`) records expiries, drops
ended and stray outside logins, retries failed creations and drops,
catches up organization notices, sends 14-day reminders and deletes stray
extract files. It exits non-zero if a drop failed or the provisioner URL is
missing. `ckan rewi-warehouse analyst-logins list` (in `ckan-cron`) lists
the outside logins with their end dates and open sessions.

**Extracts.** Analysts' downloads are zips built by the evidence worker
under `rewi.warehouse_access.extract_path` (default
`<ckan.storage_path>/warehouse_extracts`, mode 700, random file names),
not CKAN resources. They are served only to the grant's user, at most
`rewi.warehouse_access.extract_max_mb` (200) MB of CSV each, and deleted
when the grant ends. They are not backed up on purpose; exclude the folder
if your backup copies the storage path.

## Rebuilding the Warehouse

You can rebuild the Warehouse at any time, for example after a mapping
fix. `rebuild` replays each package's latest successful load from its
archived input files, so it does not need the files in the CKAN filestore.

```sh
ckan rewi-warehouse rebuild --package <dataset-name>   # one dataset
ckan rewi-warehouse rebuild                            # everything
ckan rewi-insights refresh-marts                       # then refresh the marts
```

## Commands

Each command runs as
`deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-warehouse <command>`.

| Command | What it does |
|---|---|
| `upgrade [--revision heads]` | Applies the alembic migrations as `wh_owner`. The `ckan` service runs it on start. |
| `downgrade REVISION` | Reverts migrations |
| `status` | Shows the migration revision and whether an upgrade is due, the load counts by status, and the row counts of the boundary and facility tables |
| `load-boundaries [--layer L ...] [--file F] [--url U --sha256 H] [--srid N]` | Downloads and loads the reference boundaries: states, counties, EPA ecoregions and, when configured, BCR. `--file` and `--url` need exactly one `--layer`. |
| `seed-facilities --uswtdb and/or --uspvdb [--state XX ...] [--file SOURCE PATH ...]` | Registers facilities from the USGS wind-turbine and solar databases. Facilities that a REWI package registered are kept. |
| `promote PACKAGE_ID` | Promotes one dataset now, at its current files. It needs a successful package validation of those files. |
| `rebuild [--package ID]` | Replays the latest successful load of every package, or of one, from the input archive |
| `sync-catalog [--full] [--dry-run] [--package ID ...]` | Copies the CKAN metadata into `catalog.*` again. `--full` covers every record, retracts what CKAN no longer has, withdraws loaded datasets that are no longer contributed or are under embargo, and queues the promotion of contributed, valid datasets whose current files are not loaded. `--dry-run` changes nothing and prints how many datasets `--full` would retract, withdraw and promote. Runs nightly with `--full`. |
| `prune-archive [--dry-run]` | Keeps only the current and the previous archived load of each package. Runs nightly. |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| A dataset passed validation but was never loaded | It is not contributed or is under embargo (expected), or the promotion job failed or did not run | Read `deploy/bin/compose.sh logs ckan-worker-evidence`, the **Wildlife Evidence Warehouse** panel of the organization dashboard, and `SELECT * FROM lineage.load_run WHERE package_id = ...` |
| Loads fail with GBIF timeouts | GBIF answers too slowly | Raise `rewi.warehouse.gbif_timeout`, or set `rewi.warehouse.gbif_enabled = false` to load without taxon matching |
| Facilities are not matched | The Warehouse could not match the rows to a registered facility | The dataset's Administrators or Data Managers fix the codes, as in [Facility review](../admin/facility-review.md). The rows are listed in `lineage.unresolved_facility`. |
| Facility keys stay unmatched after the codes were fixed | Changing a dataset's **Facilities** field, or registering a new facility, does not load the dataset again. Only a change to its files does. | Run `ckan rewi-warehouse promote <dataset>` to load it again with the current facilities. |
| A load is stuck in `running` | A worker was killed during the load, for example by the job timeout `rewi.warehouse.promote_job_timeout` | Run `ckan rewi-warehouse promote <dataset>` to load it again |
