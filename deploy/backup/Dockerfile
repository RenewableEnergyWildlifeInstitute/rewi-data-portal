# syntax=docker/dockerfile:1
#
# rewi/backup -- the transient backup / restore job (architecture.md 12.2).
#
# postgres:17-alpine gives pg_dump/pg_restore of the same major version as the
# cluster (a newer pg_dump can read an older server, never the reverse); Alpine
# packages restic. Started only by host systemd timers and deploy/bin scripts:
#     docker compose --profile batch run --rm backup            # nightly backup
#     docker compose --profile restore run --rm restore ...     # restore
#
# Build context is deploy/ (compose.yaml), so the healthchecks wrapper shared
# with ckan-cron can be copied in.

FROM postgres:17-alpine@sha256:b0f9560a2de083e2cc7382e75f808c7381a32852a7ec49117deedb300e552b24

LABEL org.opencontainers.image.title="rewi/backup" \
      org.opencontainers.image.description="REWI portal backup/restore: pg_dump + restic to S3-compatible storage" \
      org.opencontainers.image.vendor="REWI"

# restic 0.18.x from Alpine community (0.18.1 at the time of writing). The
# scripts need >= 0.17 for --stdin-from-command and --retry-lock. `~0.18` lets
# Alpine's package revision move while holding the minor version.
RUN apk add --no-cache 'restic~0.18' jq ca-certificates tzdata \
 && restic version

COPY backup/lib.sh /usr/local/lib/rewi-backup/lib.sh
COPY backup/backup.sh /usr/local/bin/backup.sh
COPY backup/restore.sh /usr/local/bin/restore.sh
COPY cron/run-job.sh /usr/local/bin/run-job.sh
RUN chmod 0755 /usr/local/bin/backup.sh /usr/local/bin/restore.sh /usr/local/bin/run-job.sh

ENV TZ=UTC
# Runs as root on purpose: it reads every file in ckan_storage, and a restore
# must recreate them with their original owner (the ckan user, uid 503).
ENTRYPOINT []
CMD ["/usr/local/bin/backup.sh"]
