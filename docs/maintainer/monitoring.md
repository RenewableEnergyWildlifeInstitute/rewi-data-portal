# Monitoring and incidents

## What to watch

| Check | How | Alert when |
|---|---|---|
| Portal up | External uptime check (free tier) on `https://<portal>/api/3/action/status_show` | Not `"success": true` for 5 minutes |
| Apps up | Uptime check on `https://<portal>/apps/<slug>/healthz` (no login needed) | Not 200 |
| TLS | Certificate expiry monitor | Under 14 days left. Caddy renews at 30. |
| Scheduled jobs | healthchecks.io, one check per job: `HC_URL_<JOB>` in `deploy/.env` | A ping is late or reports failure |
| Disk | Host alert on the data volume | Above 80% |
| Errors (optional) | Sentry free tier | New issue |

The ping names match the jobs: `HC_URL_HARVEST_RUN`,
`HC_URL_TRACKING_UPDATE`, `HC_URL_ACCESS_EXPIRE`,
`HC_URL_ACCESS_RECONCILE_ACTIVITY`, `HC_URL_INSIGHTS_REFRESH_MARTS`,
`HC_URL_WAREHOUSE_PRUNE_ARCHIVE`, `HC_URL_WAREHOUSE_SYNC_CATALOG` (all in
`ckan-cron`), and `HC_URL_BACKUP`, `HC_URL_COVARIATES_REFRESH`,
`HC_URL_FIT_SIM_MODEL`, `HC_URL_RESTORE_TEST` (host timers). Set each
healthchecks.io check's period to its schedule (15 minutes, daily, weekly or
quarterly) with a grace period.

## Everyday commands

```sh
make ps                      # status and health of every service
make logs SERVICE=ckan       # follow one service's logs
make smoke                   # the post-deploy checks, any time
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini jobs list   # queued jobs
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-warehouse status
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-insights status
systemctl list-timers 'rewi-*'
```

Logs are Docker `json-file` logs, capped at 5 × 20 MB per container. Caddy
writes JSON access logs to stdout.

## Known behaviour that is not a fault

- **Workers restarting about every 6.5 minutes when idle**, on WSL2 hosts:
  redis-py raises a socket `TimeoutError`, the RQ worker exits, and compose
  restarts it. This has not been seen on a normal Linux VM. It is
  harmless, because no job is lost.
- **xloader `NotFound` errors** in `ckan-worker` right after a dataset is
  deleted: the job ran after its resource was purged.
- **Mail errors with no SMTP server configured.** When `CKAN_SMTP_SERVER`
  is empty, CKAN falls back to `localhost` and each notice logs a mail
  error. Configure SMTP. The requests themselves still work.

## Incident checklist

1. **Is it up?** Run `make ps` and `make smoke`. Note what fails.
2. **Disk full?** `df -h`; `docker system df`. The usual causes are logs
   (capped), old images (`docker image prune`) and the archive
   (`ckan rewi-warehouse prune-archive --dry-run`).
3. **One service unhealthy?** Read `make logs SERVICE=<name>`, then
   `deploy/bin/compose.sh restart <name>`. The workers, cron and harvest
   consumers can be restarted at any time (`make restart-workers`).
4. **Database down?** Check `make logs SERVICE=db`. Do not delete the
   `pg_data` volume. If it is corrupt, follow
   [Backups and restore](backups.md#restoring).
5. **Search empty or wrong?** Rebuild the index:
   `deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini search-index rebuild`.
6. **Dashboards stale?** Run `rewi-insights status`, then `refresh-marts`.
7. **Jobs piling up?** Run `ckan jobs list`. Check that `ckan-worker` and
   `ckan-worker-evidence` are running, and read their logs.
8. **Suspected data exposure?** Change the dataset's tier to PRIVATE first,
   since this takes effect at once. Then read its downloads in the audit
   tables (`rewi_download_event`, `rewi_audit` in the `ckan` database) and
   the Governance tab, and tell the owning organization.
9. **After the incident**, write down what happened, when, and the fix.
   If a configuration assumption turned out wrong, add a row to the
   [verification log](verification-log.md).
