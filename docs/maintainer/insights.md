# Insights marts

The public statistics, the coverage map, the logged-in dashboards, project
effort and the organization dashboard's Warehouse boxes all read
**marts**: materialized views and `SECURITY DEFINER` functions in the
`mart` schema of `rewi_evidence`. The SQL lives in
`ckanext/rewi_schemas/insights/marts/*.sql`. It is applied outside alembic,
because the marts are derived data and can be dropped and rebuilt at any
time.

| Mart | Feeds | Tiers included |
|---|---|---|
| `mart.coverage_state`, `mart.coverage_hex50k` | Coverage map (R15) | Metadata counts from PUBLIC and META-ONLY; measures from PUBLIC |
| `mart.public_stats` | `/insights`, home page (R24) | Species, trap-days and GPS fixes from PUBLIC only |
| `mart.state_summary_registered`, `mart.species_by_region_registered` | `/insights/explore` (R25), with the 5/3 rule | PUBLIC + aggregate-use |
| `mart.org_load_status(org_id)`, `mart.org_row_counts(org_id)` | Organization dashboard (R23) | That organization's data; CKAN checks membership first |
| `mart.project_effort` | Project pages | PUBLIC for anonymous visitors; PUBLIC + aggregate-use for logged-in users |
| `mart.sim_training_set` | The simulator's model fit (`wh_trainer` only) | PUBLIC + aggregate-use |

## Commands

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-insights <command>
```

| Command | What it does |
|---|---|
| `refresh-marts` | Refresh every mart as `wh_owner`. It recreates them first when they are missing, or when their SQL or the thresholds changed. Runs nightly at 03:00 UTC from `ckan-cron`. |
| `refresh-marts --recreate` | Drop and recreate every mart from its SQL, re-templated from the current settings |
| `refresh-marts --if-stale` | Build only marts that are missing or outdated, and leave up-to-date marts alone. The `ckan` container runs this on start. Cannot be combined with `--recreate`. |
| `status` | When the marts were built and refreshed, with which thresholds, the row count of each, and whether the SQL or thresholds changed since |
| `render-sql` | Print the mart SQL as it would be applied with the current settings, without touching the database |

Besides the nightly run, every successful Warehouse load, retraction, tier
change or aggregate-use change enqueues a debounced refresh (job id
`rewi-marts`, queue `evidence`). Dashboards therefore catch up within
minutes. Results are cached in Redis for `rewi.insights.cache_seconds`
(600). A refresh starts a new cache generation, so new numbers appear at
once.

## A fresh deployment

On start, the `ckan` container runs `refresh-marts --if-stale`, so a new
portal does not wait for the nightly job and show *being prepared*. On a very
large Warehouse whose rebuild would delay start-up, set
`REWI_BUILD_MARTS_ON_START=false` on the `ckan` service, and run
`refresh-marts` by hand or let the cron job do it.

## Changing the 5/3 rule

`rewi.insights.min_studies` (5) and `rewi.insights.min_owners` (3), in
`70-insights.ini`, are templated into the mart SQL. After changing them:

1. rebuild and restart CKAN. The next refresh notices the changed
   template and rebuilds the marts. To do it at once, run `refresh-marts
   --recreate`;
2. set the **same** values as `REWI_MIN_STUDIES` and `REWI_MIN_OWNERS` for
   the `r-batch` service, and refit the model (`rewi-fit-sim-model`), so the
   simulator releases a species exactly when the dashboards would.

A "study" is a distinct research project, or the dataset itself when it has
no project (`catalog.package.study_id`).
