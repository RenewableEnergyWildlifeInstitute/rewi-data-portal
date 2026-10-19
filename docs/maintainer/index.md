# Maintainers

This section is for whoever installs, runs and upgrades the portal: the
people with SSH access to the server.

The whole portal is **one Docker Compose project on one VM** (R6, R30),
defined in `deploy/compose.yaml`, with an overlay for development
(`compose.dev.yaml`) and staging (`compose.staging.yaml`). Every command
goes through `make` or `deploy/bin/compose.sh`, so the Makefile, the scripts
and the systemd units always agree on which compose files make up an
environment. Run `make help` for the list of targets.

```mermaid
--8<-- "docs/diagrams/containers-network.mmd"
```

## Services

| Service | Image | Role | Memory |
|---|---|---|---|
| `proxy` | `caddy:2.10-alpine` | TLS (Let's Encrypt), HSTS, routing of `/`, `/apps/<slug>/`, `/docs/`; strips client `X-Rewi-*` headers | 64 MB |
| `ckan` | `rewi/ckan` (`FROM ckan/ckan-base:2.11.6-py3.10`) | Web (uwsgi). The only service that runs migrations (`CKAN_RUN_MIGRATIONS=true`). | 1.5 GB |
| `ckan-worker` | same | `ckan jobs worker default`: resource validation, xloader, mail | 1 GB |
| `ckan-worker-evidence` | same | `ckan jobs worker evidence`: package validation, Warehouse promotion, mart refresh | 1.5 GB |
| `ckan-cron` | same + supercronic | `deploy/cron/crontab` | 256 MB |
| `harvest-gather`, `harvest-fetch` | same | DCAT harvest consumers | 256 / 512 MB |
| `solr` | `ckan/ckan-solr:2.11-solr9-spatial` | Search index (rebuildable) | 1.5 GB |
| `redis` | `redis:7.4.11` | Job queues (db 0) and harvest queues (db 1) | 256 MB |
| `db` | `postgis/postgis:17-3.5` | Databases `ckan`, `datastore`, `rewi_evidence` | 4 GB |
| `app-solar-sim` | `rewi/solar-camtrap-sim` | The R25 simulator (Shiny) | 2 GB |
| `app-spatcovext` | `rewi/spatcovext` | Covariate extractor; profile `apps-extra`, off by default | 2 GB |
| `r-batch` | `rewi/r-batch` | Transient: nightly covariates, weekly model fit (profile `batch`) | 4 GB |
| `backup` / `restore` | `rewi/backup` (`postgres:17-alpine` + restic) | Transient: nightly backup, restores (profiles `batch`, `restore`) | 256 MB |

Only `proxy` publishes ports (80 and 443). Postgres, Solr and Redis have no
published port.

## Scheduled jobs

Inside `ckan-cron` (`deploy/cron/crontab`, times in UTC). Each job runs
through `run-job.sh`, which pings `HC_URL_<JOB>` when it is set:

| Schedule | Command |
|---|---|
| every 15 min | `ckan harvester run` |
| 01:00 | `ckan tracking update` |
| 01:30 | `ckan rewi-access expire` (grants and requests; reminders) |
| 01:45 | `ckan rewi-access reconcile-activity` (activity labels of private datasets) |
| 03:00 | `ckan rewi-insights refresh-marts` |
| 03:30 | `ckan rewi-warehouse prune-archive` |
| 04:00 | `ckan rewi-warehouse sync-catalog --full` |

On the host, through systemd timers (`deploy/systemd/`, installed with
`make install-systemd`):

| Timer | When (UTC) | Runs |
|---|---|---|
| `rewi-covariates-refresh.timer` | daily 00:30 | `r-batch Rscript jobs/covariates_refresh.R` |
| `rewi-backup.timer` | daily 02:00 | `backup` |
| `rewi-fit-sim-model.timer` | Sundays 05:00 | `r-batch Rscript jobs/fit_sim_model.R` |
| `rewi-restore-test.timer` | staging only, 7 Jan/Apr/Jul/Oct 06:00 | `deploy/bin/restore-test.sh` |

## Pages in this section

- [Installation](install.md): a new server, `.env`, configuration fragments.
- [Configuration reference](config-reference.md): every `rewi.*` and `ckan.auth.*` key.
- [Backups and restore](backups.md): the nightly backup, restores and the drill.
- [Upgrades](upgrades.md): CKAN 2.11.x patches and the 2.12 checklist.
- [Harvesting](harvesting.md): DCAT harvest sources.
- [Evidence Warehouse](warehouse.md): the `rewi_evidence` database, its roles, analyst access and rebuilds.
- [Insights marts](insights.md): the dashboards' summary tables.
- [Monitoring and incidents](monitoring.md): uptime checks, logs and an incident checklist.
- [Hosting costs](costs.md): the budget (R30).
- [Verification log](verification-log.md): what was checked in containers, and when.

## The component view

```mermaid
--8<-- "docs/diagrams/component.mmd"
```
