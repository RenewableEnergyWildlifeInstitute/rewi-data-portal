# Monitoring and incidents

This page lists what to monitor and the commands for checking the portal.
It gives a checklist for handling an incident, and describes messages
that look like faults but are not.

## What to watch

Set up these checks for production:

| Check | How | Alert when |
|---|---|---|
| Portal up | An external uptime check on `https://<portal>/api/3/action/status_show`. A free tier is enough. | The response is not `"success": true` for 5 minutes |
| Apps up | An uptime check on `https://<portal>/apps/<slug>/healthz`, which needs no login | The status is not 200 |
| TLS | A certificate expiry monitor | Fewer than 14 days are left. Caddy renews at 30 days. |
| Scheduled jobs | One healthchecks.io check per job, with its URL in `HC_URL_<JOB>` in `deploy/.env` | A ping is late or reports a failure |
| Disk | A host alert on the data volume | Use is above 80% |
| Errors | Optionally, the Sentry free tier | A new issue appears |

Each scheduled job pings its own check. The first ten jobs run in
`ckan-cron`, and the others are host timers. Set each check's period to
the job's schedule, with a grace period:

| Variable | Job | Period |
|---|---|---|
| `HC_URL_HARVEST_RUN` | `ckan harvester run` | 15 minutes |
| `HC_URL_ACCESS_LIFT_EMBARGOES` | `ckan rewi-access lift-embargoes` | Daily |
| `HC_URL_TRACKING_UPDATE` | `ckan tracking update` | Daily |
| `HC_URL_ACCESS_EXPIRE` | `ckan rewi-access expire` | Daily |
| `HC_URL_WAREHOUSE_ANALYST_LOGINS` | `ckan rewi-warehouse analyst-logins sync` | Daily |
| `HC_URL_ACCESS_RECONCILE_ACTIVITY` | `ckan rewi-access reconcile-activity` | Daily |
| `HC_URL_DOI_SYNC` | `ckan rewi-doi sync` | Daily |
| `HC_URL_INSIGHTS_REFRESH_MARTS` | `ckan rewi-insights refresh-marts` | Daily |
| `HC_URL_WAREHOUSE_PRUNE_ARCHIVE` | `ckan rewi-warehouse prune-archive` | Daily |
| `HC_URL_WAREHOUSE_SYNC_CATALOG` | `ckan rewi-warehouse sync-catalog --full` | Daily |
| `HC_URL_BACKUP` | `rewi-backup.timer` | Daily |
| `HC_URL_COVARIATES_REFRESH` | `rewi-covariates-refresh.timer` | Daily |
| `HC_URL_FIT_SIM_MODEL` | `rewi-fit-sim-model.timer` | Weekly |
| `HC_URL_RESTORE_TEST` | `rewi-restore-test.timer` on staging | Quarterly |

[Scheduled jobs](index.md#scheduled-jobs) gives the time of each job.

## Handling an incident

Work through this checklist when the portal or a job fails. Commands that
start with `ckan` run inside the `ckan` container, as in
[Everyday commands](#everyday-commands).

1. Run `make ps` and `make smoke`, and note what fails.
2. Check the disk with `df -h` and `docker system df`. The usual causes of
   a full disk are logs, old images, the build cache and the Warehouse
   archive. Logs are capped. To free image space, see
   [Preparing the servers](apps.md#preparing-the-servers):
   `docker image prune` removes only untagged images, and you must never
   use `docker image prune -a`. To see what pruning the archive would
   delete, run `ckan rewi-warehouse prune-archive --dry-run`.
3. If one service is unhealthy, read `make logs SERVICE=<name>`, then run
   `deploy/bin/compose.sh restart <name>`. You can restart the workers,
   `ckan-cron` and the harvest consumers at any time with
   `make restart-workers`. Restarting `proxy` or `ckan` loads the files
   checked out now. If a `git pull` has not been deployed yet, run steps
   5 and 6 of [Deploying apps](apps.md#deploying) instead.
4. If the database is down, read `make logs SERVICE=db`. Do not delete
   the `pg_data` volume. If the database is corrupt, restore it as in
   [Backups and restore](backups.md#restoring).
5. If search results are empty or wrong, rebuild the index:
   `deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini search-index rebuild`.
6. If the dashboards are stale, run `ckan rewi-insights status`, then
   `ckan rewi-insights refresh-marts`.
7. If jobs pile up, run `ckan jobs list`. Check that `ckan-worker` and
   `ckan-worker-evidence` are running, and read their logs.
8. If you suspect a data exposure, first change the dataset's tier to
   Private, which takes effect at once. Then read its downloads in the
   audit tables `rewi_download_event` and `rewi_audit` in the `ckan`
   database, and on the dataset's **Governance** tab. Tell the owning
   organization.
9. After the incident, write down what happened, when, and the fix. If a
   configuration assumption turned out wrong, add a row to the
   [verification log](verification-log.md).

## Everyday commands

These commands show the state of the portal. They change nothing.

```sh
make ps                      # status and health of every service
make logs SERVICE=ckan       # follow one service's logs
make smoke                   # the post-deploy checks, any time
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini jobs list   # queued jobs
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-warehouse status
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-insights status
systemctl list-timers 'rewi-*'
```

Logs are Docker `json-file` logs, capped at 5 files of 20 MB per
container. Caddy writes JSON access logs to stdout.

## Messages that are not faults

| Symptom | Cause | Action |
|---|---|---|
| On a WSL2 host, idle workers restart about every 6.5 minutes | redis-py raises a socket `TimeoutError`, the RQ worker exits, and compose restarts it. This has not been seen on a normal Linux VM. | None. No job is lost. |
| xloader `NotFound` errors in `ckan-worker` just after a dataset is deleted | The job ran after its resource was purged | None |
| A mail error for each notice | `CKAN_SMTP_SERVER` is empty, so CKAN falls back to `localhost`. The requests themselves still work. | Configure SMTP |
| `verification mail to <name> not sent; activation link: ...` | A new account's activation mail failed, usually because SMTP is not configured. The account stays pending and cannot log in. | Configure SMTP. To let the person in now, pass them the logged link or run `ckan rewi-access verify-user <name>`. |
