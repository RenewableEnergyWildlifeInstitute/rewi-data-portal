# Insights marts

The public statistics, the coverage map, the logged-in dashboards, project
effort and the organization dashboard's Warehouse panel all read marts.
*Marts* are materialized views and `SECURITY DEFINER` functions in the
`mart` schema of `rewi_evidence`. This page describes the marts, how they
are refreshed, and how to build them on a new portal or change the 5/3
rule.

The mart SQL is in `ckanext/rewi_schemas/insights/marts/*.sql`. It is
applied outside the Warehouse migrations, because the marts are derived
data that can be dropped and rebuilt at any time.

## Marts

In this table, *contributed datasets* are the datasets in the Warehouse:
Public datasets and those whose owners contribute them to the Evidence
Warehouse, when they are not under embargo. Only these are loaded, so
every measure taken from the data comes from them.

| Mart | Feeds | Data included |
|---|---|---|
| `mart.coverage_state`, `mart.coverage_hex50k` | The coverage map | Metadata counts from Public and Restricted Access datasets. Measures from Public datasets only. |
| `mart.public_stats` | `/insights` and the home page | Species, trap-days and GPS fixes from Public datasets only |
| `mart.state_summary_registered`, `mart.species_by_region_registered` | `/insights/explore`, with the 5/3 rule | Contributed datasets of every tier |
| `mart.org_load_status(org_id)`, `mart.org_row_counts(org_id)` | The organization dashboard | The organization's own data. CKAN checks membership first. |
| `mart.project_effort` | Project pages | Public datasets for anonymous visitors. Contributed datasets of every tier for logged-in users. |
| `mart.sim_training_set` | The simulator's model fit, through `wh_trainer` only | Contributed datasets of every tier |

## Refreshes

`ckan-cron` refreshes every mart at 03:00 UTC each night. In addition,
every successful Warehouse load, retraction, tier, contribution or embargo
change queues a refresh. This job, `rewi-marts` on the `evidence` queue,
is debounced, so the dashboards catch up within minutes.

The portal caches mart results in Redis for `rewi.insights.cache_seconds`,
which is 600 seconds. A refresh starts a new cache generation, so new
numbers appear at once.

## Building the marts on a new portal

Each time it starts, the `ckan` container runs
`ckan rewi-insights refresh-marts --if-stale`. A new portal therefore does
not wait for the nightly job, and does not show "being prepared".

On a very large Warehouse, this build can delay the start. In that case,
set `REWI_BUILD_MARTS_ON_START=false` on the `ckan` service. Then run
`refresh-marts` by hand, or let the nightly job build the marts.

## Changing the 5/3 rule

A cell of a logged-in dashboard is shown only when it holds at least
`rewi.insights.min_studies` studies, from at least
`rewi.insights.min_owners` owning organizations. The defaults are 5 and 3.
A *study* is a distinct research project, or the dataset itself when it
has no project. The Warehouse stores it in `catalog.package.study_id`.

The two settings are in `70-insights.ini`, and the mart SQL is templated
from them. To change them:

1. Change both settings in `70-insights.ini`, then rebuild and restart
   CKAN, as in [Changing a setting](install.md#changing-a-setting). The
   next refresh notices the changed template and rebuilds the marts. To
   rebuild them at once, run `ckan rewi-insights refresh-marts --recreate`.
2. Set the same values as `REWI_MIN_STUDIES` and `REWI_MIN_OWNERS` in the
   `r-batch` service of `deploy/compose.yaml`.
3. Refit the simulator's model:

    ```sh
    sudo systemctl start rewi-fit-sim-model.service
    ```

The simulator then releases a species exactly when the dashboards would
show it. The infrastructure tests fail while the two pairs of values
differ.

## Commands

Each command runs as
`deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-insights <command>`.

| Command | What it does |
|---|---|
| `refresh-marts` | Refreshes every mart as `wh_owner`. It first recreates the marts that are missing, or whose SQL or thresholds changed. `ckan-cron` runs it nightly at 03:00 UTC. |
| `refresh-marts --recreate` | Drops every mart and creates it again from its SQL, templated from the current settings |
| `refresh-marts --if-stale` | Builds only the marts that are missing or outdated, and leaves the others alone. The `ckan` container runs it on start. It cannot be combined with `--recreate`. |
| `status` | Shows when the marts were built and refreshed, with which thresholds, the row count of each, and whether the SQL or the thresholds changed since |
| `render-sql` | Prints the mart SQL as it would be applied with the current settings, without touching the database |
