# Upgrades

This page describes how the portal's versions are pinned, how to apply the
monthly updates, and how to roll an upgrade back. It ends with the
checklist for the deferred move to CKAN 2.12.

## Pinned versions

Every version the portal depends on is pinned, and changes only through a
pull request:

| What | Pinned in | How it is bumped |
|---|---|---|
| Docker images: `caddy`, `postgis`, `ckan-solr`, `redis`, `ckan-base`, `rocker/r-ver` and `postgres` | `deploy/compose.yaml` and the Dockerfiles, with digests | Renovate pull request |
| CKAN extensions: scheming, the validation fork, dcat, harvest, xloader, spatial and pages | `ckan/requirements-ext.txt`, as versions or git SHAs | Renovate pull request |
| supercronic and restic | `ckan/Dockerfile` and `deploy/backup/Dockerfile`, by sha256 | By hand |
| R packages | The `renv.lock` of each image | `renv::snapshot()` |
| Docs toolchain | `docs/tools/requirements.txt` | Renovate pull request |

Every Renovate pull request runs the full CI: the Python and R tests, the
docs build and the image builds. The nightly end-to-end suite runs too.

## Applying the monthly updates

Once a month, apply the CKAN 2.11.x patch releases and the image updates:

1. Merge the Renovate pull requests that passed CI.
2. Deploy them with steps 1 to 8 of [Deploying apps](apps.md#deploying):
   staging first, then production in a quiet hour.

A monthly update is a deploy like any other. You note the running release,
pull, run `make upgrade` and pin the image tag. On production, you pull the
commit that passed on staging. The steps after `make upgrade` matter here
too:

- A pull can change the proxy's files, which `make upgrade` does not
  load. Steps 5 and 6 check and load them.
- `make upgrade` does not rebuild the docs. Step 7 does.
- On staging, step 8 runs `make seed` if staging was reset, and
  `make e2e`.

`make upgrade` does the following:

1. It takes a backup. `SKIP_BACKUP=1` skips it.
2. It rebuilds every image against fresh base images.
3. It restarts the stack. The `ckan` service runs the migrations, as on
   [every start](install.md#starting-the-portal), and rebuilds stale
   marts.
4. It applies the DataStore permissions again and runs the smoke checks.

## Release steps: December 2026

The December 2026 release brings the access model the client decided on
2026-12-14 and 2026-12-15 (contribution to the Evidence Warehouse separate
from the tier, embargoes, Private datasets kept out of projects and
papers, Warehouse access for outside analysts) and the REWI standards
changes (REWI Observational, sampling locations, REWI Passive Acoustic and
REWI Camera Trap). Apply it in this order, on staging first. The `ckan`
commands run in the `ckan` container, as
`deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini <command>`.

1.  **Back up.** `make backup`. Several steps below change data that only
    the backup can restore.

2.  **Pull the release and update `deploy/.env`.** Add the line
    `WH_PROVISIONER_PASSWORD=CHANGE_ME_WH_PROVISIONER_PASSWORD` from
    `deploy/.env.example` and run `make secrets`, which replaces only the
    new placeholder. This is the password of `wh_provisioner`, the login
    that creates outside analysts' Warehouse logins
    ([Outside analysts](warehouse.md#outside-analysts)). Compose refuses to
    start without it. Add the two new health checks too:
    `HC_URL_ACCESS_LIFT_EMBARGOES` (daily, 00:10 UTC) and
    `HC_URL_WAREHOUSE_ANALYST_LOGINS` (daily, 01:40 UTC); see
    [Monitoring](monitoring.md).

3.  **Create the new database roles.** Restart only the database, so that it
    sees the new password, then re-apply the bootstrap scripts:

    ```bash
    deploy/bin/compose.sh up -d db
    make db-bootstrap
    ```

    This creates `wh_analyst_ext`, `wh_gatekeeper` and `wh_provisioner` and
    the `gatekeeper` functions. It must come before the next step, because
    the Warehouse migration `wh0007` grants to these roles.

4.  **Rebuild and migrate.** `SKIP_BACKUP=1 make upgrade` (you backed up in
    step 1). It rebuilds every image, which brings the new licence titles
    (`ckan/config/licenses.json`), the new package types and the two new
    cron jobs (`ckan rewi-access lift-embargoes` and
    `ckan rewi-warehouse analyst-logins sync`). The `ckan` service then
    runs the migrations on start:

    - `rewi_schemas` `5c8e2f41a7b3`: renames the package type
      `rewi_solar_observational_1_0_0` to `rewi_observational_1_0_0`
      ([Renamed package types](#renamed-package-types));
    - `rewi_access` `d5e8a1c3f7b2`: the Warehouse access request and
      grant tables;
    - the Warehouse, `wh0004` to `wh0008`: contribution and embargo
      (`wh0004_contribution`), the schema rename to
      `renewable_wildlife_obs` (`wh0005`), sampling locations (`wh0006`),
      outside analysts' row security (`wh0007_analyst_ext`) and the
      shared REWI tables moved to `core`
      (`wh0008_core_sampling_locations`, see
      [Renamed package types](#renamed-package-types)).

    Check that `ckan rewi-warehouse status` reports no upgrade due. If the
    `ckan` service failed to start, read
    `deploy/bin/compose.sh logs ckan`: a failed `wh0007` usually means
    step 3 was skipped.

5.  **Bring the Warehouse in line with contribution and embargo.** Data
    loaded before this release were loaded whether or not their owners
    contributed them. Check, then reconcile:

    ```bash
    ckan rewi-warehouse sync-catalog --full --dry-run   # counts only
    ckan rewi-warehouse sync-catalog --full
    ```

    It refreshes the catalog (embargo dates, hidden organizations, the
    renamed package type), withdraws the loaded datasets that are not
    contributed, and queues contributed, valid datasets whose files are not
    loaded. The evidence worker does the loads in the background.

6.  **Remove Private datasets from projects and papers.**
    `ckan rewi-research sever-private-links --dry-run`, then without
    `--dry-run`; see
    [Private datasets out of projects and papers](#private-datasets-out-of-projects-and-papers).

7.  **Rebuild the search index**, because the package-type rename does not
    reindex:
    `ckan search-index rebuild`.

8.  **Refresh the marts** once the loads queued in step 5 have finished
    (the organization dashboards show their status):
    `ckan rewi-insights refresh-marts`.

9.  **Restart the workers**, which load package types and code only when
    they start: `make restart-workers`.

10. **Check the scheduled jobs.** The next night, the two new health checks
    should receive their first pings.

11. **Tell data owners** that datasets uploaded in the old REWI
    Observational layout (`locations.csv`) fail validation the next time
    they are checked and must be uploaded again
    ([Renamed package types](#renamed-package-types)), and that Restricted
    Access and Private data are now in the Warehouse only if they tick
    **Contribute to the Evidence Warehouse**
    ([Tiers, contribution and embargo](../admin/tiers-and-aggregate-use.md)).

A checkout on Windows made before the repository had a `.gitattributes`
file may still hold files with Windows line endings, which break the
images. Check out every file again as described in
[Troubleshooting](install.md#troubleshooting) before step 4.

On a dev or staging stack with demo data, `make seed` adds what is new,
but datasets that already exist keep their earlier descriptions; reset the
demo data (`ckan rewi-seed demo --reset`) to get the current ones.

## Upgrades that change the search index

Some releases change how records are indexed for search. The records
indexed before such an upgrade keep the old form until they are next
edited, so after `make upgrade` rebuild the index once:

```
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini search-index rebuild
```

Search keeps working while it runs. Releases that need it:

- **Taxa and States filters as single values.** Before this change, each
  record's whole list of taxa or states was one filter value, such as
  `["Canis latrans", "Puma concolor"]`. Until the rebuild, the Taxa and
  States filters on `/search` are empty for older records.

## Re-cleaning study areas

Study areas saved before November 2026 kept the text that was uploaded,
including names and notes from the file, and projects' study areas were
not generalised. After deploying this release, and whenever the
generalisation rules in `access/geo.py` or `access/geo/county_clusters.json`
change, run:

```bash
ckan -c $CKAN_INI rewi-access reclean-spatial --dry-run   # counts only
ckan -c $CKAN_INI rewi-access reclean-spatial
```

It re-cleans every dataset and project study area, recomputes what
outsiders see, fills in `rewi_spatial_source`, blanks any project area that
cannot be read, and reindexes the changed records. It creates no activity
and is safe to run again: a second run changes nothing.

## Renamed package types

When the REWI standards rename a profile, the portal's package-type key
follows, and a `rewi_schemas` migration moves the existing datasets to the
new key. It runs with the other migrations when the `ckan` service starts,
so `make upgrade` applies it. It changes each dataset's
`rewi_package_type`, each file's `validation_template` and the package
validation history. It creates no activity, and it does not reindex, so
afterwards run:

```bash
ckan -c $CKAN_INI search-index rebuild
ckan -c $CKAN_INI rewi-warehouse sync-catalog --full
```

The first refreshes the type shown on dataset pages and the search
filters. The second refreshes the type the Warehouse catalog and the
Insights marts group by. Restart the workers too, because they load the
package types only when they start. Releases that rename a type:

- **REWI Solar Observational became REWI Observational** (December
  2026): `rewi_solar_observational_1_0_0` became
  `rewi_observational_1_0_0`, migration `5c8e2f41a7b3`. The same release
  moved plot dimensions out of `locations.csv` into
  `location_dimensions.csv`, and `trackingType` and `panelDensity` out of
  `location_facilities.csv` into `location_solar_arrays.csv`. The
  migration does not change the files, so a dataset uploaded before this
  release fails validation the next time it is checked. Its owner must
  upload the files again in the new layout. The demo datasets come from
  `make seed`, which writes the new layout. The same release renames the
  Warehouse schema `solar_obs` to `renewable_wildlife_obs` (Warehouse
  revision `wh0005_renewable_wildlife_obs`, applied by `rewi-warehouse
  upgrade` on start). The rows, grants and row security are kept; analysts'
  saved queries that name `solar_obs` must be changed.
- **Locations became sampling locations** (December 2026, standards
  49dfb52): no package-type key changes, but the REWI Observational and
  REWI Passive Acoustic files were renamed (`locations.csv` →
  `sampling_locations.csv`, `location_*.csv` → `sampling_location_*.csv`,
  `location_transmission_lines.csv` → `sampling_location_powerlines.csv`;
  `locationID` → `samplingLocationID`), and `sampling_location_facilities`
  gained fencing columns. Datasets uploaded before this release fail
  validation the next time they are checked; their owners upload the files
  again. Warehouse revision `wh0006_sampling_locations` renames the tables
  and columns of `renewable_wildlife_obs` to match (`location` →
  `sampling_location`, `location_pk` → `sampling_location_pk`, ...), adds
  the fence columns, and lets a sampling location be in several groups of
  one type. Rows, grants and row security are kept; analysts' saved queries
  that name `location*` there must be changed. Re-seed the demo datasets
  with `make seed`.
- **Sites, sampling locations and taxon lists moved to `core`** (December
  2026, Warehouse revision `wh0008_core_sampling_locations`, applied by
  `rewi-warehouse upgrade` on start). REWI Observational, Camera Trap and
  Passive Acoustic packages share these tables, so they left
  `renewable_wildlife_obs`: `sampling_location`,
  `sampling_location_habitat`, `sampling_location_management` and
  `sampling_location_group` keep their names in `core`;
  `renewable_wildlife_obs.site` became `core.rewi_site` and
  `renewable_wildlife_obs.taxon` became `core.package_taxon` (`core.site`
  and `core.taxon` exist already), with their keys, indexes and sequences
  renamed to match. Rows, columns, grants and row security are kept, and
  surveys and observations still point at them. Nothing to reload. Tell
  REWI staff and outside analysts: saved queries that name these tables
  in `renewable_wildlife_obs` must be changed.

## Private datasets out of projects and papers

The release of December 2026 that keeps Private datasets out of research
projects and papers, and stops projects from being Private (client
decision 2026-12-14), refuses such links on every new save. Links made
before it stay until you run, once, after deploying:

```bash
ckan -c $CKAN_INI rewi-research sever-private-links --dry-run   # report only
ckan -c $CKAN_INI rewi-research sever-private-links
```

It removes the research project from every Private dataset, removes
Private datasets from papers' **Datasets used**, and makes every Private
project of a visible organization Public. Each change writes a
`rewi_audit` row (`research.project_link_severed`,
`research.paper_link_severed`, `research.project_made_public`) and the
Administrators of each organization concerned get one email listing them.
A Private project led by a hidden organization is not changed: the command
lists it, and a sysadmin moves it to a visible lead organization or
deletes it. The command prints counts, exits with status 1 if a record
could not be changed, and is safe to run again: a second run finds nothing
to do.

## Rolling back an upgrade

Images are tagged with the commit they were built from. To go back to the
previous release, check out its commit and start its images with
`--no-build`. [Rolling back](apps.md#rolling-back) in Deploying apps gives
the commands for the whole release. It also covers a migration that the
old code cannot read, which needs the backup that `make upgrade` took.

!!! warning
    `REWI_IMAGE_TAG=<previous sha> make up` is not a rollback. `make up`
    runs `compose up --build`, which rebuilds every image from the files
    checked out now and stores the result under the old tag.

## Extension pins

Re-check these pins on every bump of the extension:

| Extension | Pin and what to check |
|---|---|
| ckanext-validation | The qld-gov-au fork, pinned by SHA `ea14c1cbab50`. It reads only `run_on_create_async` and `run_on_update_async`. Do not add `run_on_*_sync` keys. |
| ckanext-dcat | Version 2.4.4 puts `q` and `fq` into catalog paging URIs unencoded, so `rewi_dcat` wraps `ckanext.dcat.logic._pagination_info` in `dcat/paging.py`. Re-check the wrapper, and run `ckan rewi-dcat crosswalk-doc docs/developer/dcat-crosswalk.md` again. |
| ckanext-xloader | The guard that keeps unvalidated data out of the DataStore relies on `IXloader.can_upload`. |

## Upgrading to CKAN 2.12

The move to CKAN 2.12 is deferred. Start it only when both of these are
true:

- [ ] Upstream ckanext-validation has merged PR #121, or the qld fork
      supports 2.12.
- [ ] The stack passes on Python 3.14, with frictionless 5.19 or later.
      Check `tableschema` too.

Then work on a branch, with CI's 2.12 matrix job green:

1. [ ] Bump `ckan/ckan-base` to 2.12 and rebuild.
2. [ ] Run `ckan db upgrade`, then `ckan datastore set-permissions`.
       `deploy/bin/datastore-permissions.sh` applies the permissions as
       the superuser.
3. [ ] Delete `ckan.csrf_protection.ignore_extensions` from
       `20-access.ini`, because 2.12 removes it. Every REWI form already
       posts `h.csrf_input()`.
4. [ ] Move the theme's search overrides into
       `package/snippets/search_results.html`.
5. [ ] Pass `--no-scheduler` to every worker except one, and consider
       moving the `ckan-cron` jobs to the 2.12 scheduler. This is not yet
       verified.
6. [ ] Add a `@toolkit.chained_auth_function` on `activity_delete` in
       `ext/access/auth.py`. It denies unless
       `rewi.governance.allow_activity_purge` is true and the user is a
       sysadmin. Restrict `ckan clean activities` the same way.
7. [ ] Optionally, use the 2.12 file storages with S3 presigned URLs.
       This is not yet verified. Downloads must still pass through the
       portal's download access check.
8. [ ] Run the end-to-end tier matrix, `make e2e`, on staging before the
       release.

Record the outcome in the [verification log](verification-log.md).
