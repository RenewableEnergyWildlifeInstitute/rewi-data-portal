#!/bin/bash
# restore.sh [RUN]: restore the production stack from a backup run (RTO 4 h,
# architecture.md 12.2). Destructive: it replaces all three databases and the
# ckan_storage and models volumes. RUN defaults to the newest complete run;
# list runs with `deploy/bin/compose.sh --profile restore run --rm restore
# /usr/local/bin/restore.sh runs`.
#
# Steps: stop everything that writes, start only db, restore (container
# `restore`), start the stack (the ckan service re-runs migrations, which is a
# no-op for a same-version backup and an upgrade for an older one), rebuild
# the Solr index (not backed up), then run the smoke checks.
#
# Set REWI_RESTORE_ASSUME_YES=yes to skip the interactive confirmation (used
# by restore-test.sh, which restores into a throwaway project).
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

run="${1:-latest}"
project="${COMPOSE_PROJECT_NAME:-$(rewi_env_value COMPOSE_PROJECT_NAME)}"
project="${project:-rewi}"

confirm() {
    [ "${REWI_RESTORE_ASSUME_YES:-}" = yes ] && return 0
    echo "This REPLACES the databases and files of compose project '$project' with backup '$run'."
    read -r -p "Type the project name to continue: " answer
    [ "$answer" = "$project" ] || rewi_die "aborted"
}

writers=(proxy ckan ckan-worker ckan-worker-evidence ckan-cron harvest-gather harvest-fetch app-solar-sim app-spatcovext)

rewi_require_env_file
confirm
rewi_log "stopping services that write"
rewi_compose --profile apps-extra stop "${writers[@]}"
rewi_compose up -d --wait db
rewi_log "restoring $run"
rewi_compose --profile restore run --rm -e REWI_RESTORE_CONFIRM=yes restore \
    /usr/local/bin/restore.sh all "$run"
rewi_log "starting CKAN"
rewi_compose up -d --wait ckan
rewi_log "rebuilding the search index"
rewi_compose exec -T ckan ckan -c /srv/app/ckan.ini search-index rebuild
if [ "${REWI_RESTORE_CKAN_ONLY:-}" = yes ]; then
    rewi_log "restore complete (CKAN only)"
    exit 0
fi
rewi_compose up -d --wait
"$REWI_DEPLOY_DIR/bin/smoke.sh"
rewi_log "restore complete"
