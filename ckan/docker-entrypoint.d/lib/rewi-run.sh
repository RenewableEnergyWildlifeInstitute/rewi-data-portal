#!/bin/bash
# rewi-run.sh COMMAND [ARGS...]
#
# Entry wrapper for every CKAN container that is not the web server
# (ckan-worker, ckan-worker-evidence, ckan-cron, harvest-gather, harvest-fetch;
# see deploy/compose.yaml) and for one-off commands such as `make seed`.
#
# Why it exists: those services replace the image's start_ckan.sh, so they
# would never reach /docker-entrypoint.d and would run on the configuration
# baked in at build time. That baked file is correct in production, but it
# misses the development overlay (ckan.ini.local.d) and, more importantly,
# skips the start-up checks: a scheming key smuggled in as an env var or a
# missing %(CKAN_...)s variable would only surface later as a confusing
# runtime error. Sourcing the same script the web container runs gives every
# CKAN process an identical ckan.ini and the same fail-fast checks.
#
# Migrations are forced off here whatever the environment says: only the
# `ckan` web service applies schema changes, so a worker can never race it.

set -u

if [ "$#" -eq 0 ]; then
    echo "usage: rewi-run.sh COMMAND [ARGS...]" >&2
    exit 64
fi

REWI_CONFIG_SCRIPT="${REWI_CONFIG_SCRIPT:-/docker-entrypoint.d/10-rewi-config.sh}"

# shellcheck source=/dev/null
CKAN_RUN_MIGRATIONS=false . "$REWI_CONFIG_SCRIPT"

exec "$@"
