# Maintainers

This section is for the people who install, run, back up, upgrade and
monitor the portal. They have SSH access to the servers.

The portal runs as one Docker Compose project on one virtual machine.
`deploy/compose.yaml` defines it, and the overlays `compose.staging.yaml`
and `compose.dev.yaml` adapt it for staging and development. Run every
command through `make` or `deploy/bin/compose.sh`, so that you use the same
compose files as the scripts and the systemd units. `make help` lists the
targets.

| Page | Covers |
|---|---|
| [Installation](install.md) | A new server, `deploy/.env` and the configuration fragments |
| [Configuration reference](config-reference.md) | Every `rewi.*` and `ckan.auth.*` setting |
| [Backups and restore](backups.md) | The nightly backup, restores and the restore drill |
| [Upgrades](upgrades.md) | Monthly updates, rollbacks and the CKAN 2.12 checklist |
| [Deploying apps](apps.md) | Putting an app on staging and production, and updating, disabling or rolling it back |
| [Harvesting](harvesting.md) | DCAT harvest sources and the records they create |
| [Evidence Warehouse](warehouse.md) | The `rewi_evidence` database: roles, analyst access, loads and rebuilds |
| [Insights marts](insights.md) | The summary tables behind the dashboards |
| [Monitoring and incidents](monitoring.md) | Uptime checks, logs and the incident checklist |
| [Hosting costs](costs.md) | The memory budget and the yearly cost |
| [Verification log](verification-log.md) | What was checked in containers, and when |

## Services

The diagram shows the containers, the networks they join (*net*) and the
volumes they use (*vol*); `ckan_storage`, which several containers share,
has its own box. Only `proxy` publishes ports, 80 and 443. PostgreSQL,
Solr and Redis have no published port.

```mermaid
--8<-- "docs/diagrams/containers-network.mmd"
```

| Service | Image | Role | Memory |
|---|---|---|---|
| `proxy` | `caddy:2.10-alpine` | TLS with Let's Encrypt, HSTS, and routing of `/`, `/apps/<slug>/` and `/docs/`. Strips any `X-Rewi-*` header a client sends. | 64 MB |
| `ckan` | `rewi/ckan`, built on `ckan/ckan-base:2.11.6-py3.10` | The web application, served by uwsgi. The only service that runs migrations: it sets `CKAN_RUN_MIGRATIONS=true`. | 1.5 GB |
| `ckan-worker` | `rewi/ckan` | Runs the `default` job queue: resource validation, xloader and mail | 1 GB |
| `ckan-worker-evidence` | `rewi/ckan` | Runs the `evidence` job queue: package validation, Warehouse promotion and mart refresh | 1.5 GB |
| `ckan-cron` | `rewi/ckan` with supercronic | Runs the jobs in `deploy/cron/crontab` | 256 MB |
| `harvest-gather`, `harvest-fetch` | `rewi/ckan` | The DCAT harvest consumers | 256 MB, 512 MB |
| `solr` | `ckan/ckan-solr:2.11-solr9-spatial` | The search index, which can be rebuilt from the database | 1.5 GB |
| `redis` | `redis:7.4.11` | Job queues in db 0 and harvest queues in db 1 | 256 MB |
| `db` | `postgis/postgis:17-3.5` | The databases `ckan`, `datastore` and `rewi_evidence` | 4 GB |
| `app-solar-sim` | `rewi/solar-camtrap-sim` | The solar camera-trap simulator, a Shiny app | 2 GB |
| `app-spatcovext` | `rewi/spatcovext` | The covariate extractor, a Shiny app. Profile `apps-extra`, off by default. | 2 GB |
| `r-batch` | `rewi/r-batch` | Transient: the nightly covariate refresh and the weekly model fit. Profile `batch`. | 4 GB |
| `backup`, `restore` | `rewi/backup`, built on `postgres:17-alpine` with restic | Transient: the nightly backup and restores. Profiles `batch` and `restore`. | 256 MB |

## Scheduled jobs

Two schedulers run the portal's jobs, and all times are UTC. Each job pings
its healthchecks.io URL, `HC_URL_<JOB>` in `deploy/.env`, when one is set.
[Monitoring and incidents](monitoring.md#what-to-watch) describes these
checks.

The `ckan-cron` container runs these jobs from `deploy/cron/crontab`,
each through `run-job.sh`:

| Schedule | Command | Purpose |
|---|---|---|
| Every 15 minutes | `ckan harvester run` | Starts the harvest jobs that are due |
| 00:10 | `ckan rewi-access lift-embargoes` | Records the embargoes that ended at midnight, queues their data for the Warehouse, and reminds owners 14 days before an embargo ends |
| 01:00 | `ckan tracking update` | Updates the page-view counts |
| 01:30 | `ckan rewi-access expire` | Expires grants and access requests, including Warehouse access requests, and sends reminders |
| 01:40 | `ckan rewi-warehouse analyst-logins sync` | Ends outside analysts' expired Warehouse grants and drops their logins, retries failed steps and sends reminders ([Warehouse](warehouse.md#outside-analysts)) |
| 01:45 | `ckan rewi-access reconcile-activity` | Restricts the activity of Private datasets to their organization |
| 02:15 | `ckan rewi-doi sync` | Syncs DOIs with DataCite; does nothing while DOI minting is off |
| 03:00 | `ckan rewi-insights refresh-marts` | Refreshes the [insights marts](insights.md) |
| 03:30 | `ckan rewi-warehouse prune-archive` | Deletes old loads from the Warehouse input archive |
| 04:00 | `ckan rewi-warehouse sync-catalog --full` | Copies the CKAN metadata into the Warehouse, withdraws data no longer contributed or under embargo, and queues contributed data not yet loaded |

The host runs these jobs through systemd timers. The units are in
`deploy/systemd/`, and `make install-systemd` installs them:

| Timer | When | Runs |
|---|---|---|
| `rewi-covariates-refresh.timer` | Daily at 00:30 | `Rscript jobs/covariates_refresh.R` in `r-batch` |
| `rewi-backup.timer` | Daily at 02:00 | The `backup` container |
| `rewi-fit-sim-model.timer` | Sundays at 05:00 | `Rscript jobs/fit_sim_model.R` in `r-batch` |
| `rewi-restore-test.timer` | Staging only, on 7 January, April, July and October at 06:00 | `deploy/bin/restore-test.sh` |

## Components

The diagram shows the portal's components and how they depend on each
other. The [architecture](../architecture.md#2-component-diagram)
describes them.

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

Background work runs in workers fed by job queues:

```mermaid
--8<-- "docs/diagrams/component-jobs.mmd"
```

The Warehouse database role each service connects as
([Evidence Warehouse](warehouse.md) lists their rights):

```mermaid
--8<-- "docs/diagrams/warehouse-roles.mmd"
```
