#!/bin/bash
# restore-test.sh: the quarterly restore drill (architecture.md 12.2).
#
# Restores the newest complete backup into a THROWAWAY compose project
# (rewi-restoretest-<timestamp>, its own volumes and networks, no proxy so no
# port clash), then proves the restore is usable:
#   * CKAN starts on the restored databases and answers status_show;
#   * row counts in the restored databases, and the number of files in the
#     filestore, equal the backup's manifest;
#   * the rebuilt Solr index holds every non-deleted package;
#   * PostGIS answers in rewi_evidence.
# The throwaway project is always removed afterwards (volumes included).
# Run on staging by deploy/systemd/rewi-restore-test.timer, which pings
# HC_URL_RESTORE_TEST via hc-run.sh; exit status 0 = drill passed.
#
# It uses the production compose file and deploy/.env (so the same image tags,
# passwords and restic repository); only the project name differs.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

rewi_require_env_file
export REWI_ENV=prod
COMPOSE_PROJECT_NAME="rewi-restoretest-$(date -u +%Y%m%d%H%M%S)"
export COMPOSE_PROJECT_NAME
run="${1:-latest}"
failures=0

cleanup() {
    rewi_log "removing throwaway project $COMPOSE_PROJECT_NAME"
    rewi_compose --profile restore --profile batch --profile apps-extra \
        down -v --remove-orphans > /dev/null 2>&1 || true
}
trap cleanup EXIT

check_equal() {
    local what="$1" expected="$2" actual="$3"
    if [ "$expected" = -1 ]; then
        echo "SKIP  $what (not present at backup time)"
    elif [ "$expected" = "$actual" ]; then
        echo "PASS  $what = $actual"
    else
        echo "FAIL  $what: backup manifest $expected, restored $actual"
        failures=$((failures + 1))
    fi
}

sql() {
    rewi_compose exec -T db psql -X -U postgres -d "$1" -tAc "$2"
}

rewi_log "restore drill into $COMPOSE_PROJECT_NAME"
rewi_compose up -d --wait db
rewi_compose --profile restore run --rm -e REWI_RESTORE_CONFIRM=yes restore \
    /usr/local/bin/restore.sh all "$run"
manifest="$(rewi_compose --profile restore run --rm -T restore \
    /usr/local/bin/restore.sh manifest "$run")"
rewi_log "manifest: $manifest"
m() { printf '%s' "$manifest" | python3 -c "import json,sys; print(json.load(sys.stdin)['counts']['$1'])"; }

# Count restored files before CKAN starts and adds its own (webassets).
restored_files="$(rewi_compose --profile restore run --rm -T restore sh -c \
    "find /data/ckan_storage -type f -not -path '/data/ckan_storage/webassets/*' | wc -l" | tr -d '[:space:]')"

rewi_compose up -d --wait ckan
rewi_compose exec -T ckan ckan -c /srv/app/ckan.ini search-index rebuild

check_equal "packages" "$(m packages)" "$(sql ckan "select count(*) from package where state <> 'deleted'")"
check_equal "resources" "$(m resources)" "$(sql ckan "select count(*) from resource where state <> 'deleted'")"
check_equal "users" "$(m users)" "$(sql ckan "select count(*) from \"user\" where state <> 'deleted'")"
check_equal "groups" "$(m groups)" "$(sql ckan "select count(*) from \"group\" where state <> 'deleted'")"
check_equal "activities" "$(m activities)" "$(sql ckan "select count(*) from activity")"
check_equal "filestore files" "$(m files 2>/dev/null || echo -1)" "$restored_files"
if [ "$(m load_runs)" != -1 ]; then
    check_equal "warehouse load_runs" "$(m load_runs)" "$(sql rewi_evidence "select count(*) from lineage.load_run")"
fi
indexed="$(rewi_compose exec -T ckan wget -q -O - \
    'http://solr:8983/solr/ckan/select?q=*:*&fq=site_id:rewi&rows=0&wt=json' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["response"]["numFound"])')"
check_equal "solr documents after rebuild" "$(m packages)" "$indexed"

"$REWI_DEPLOY_DIR/bin/smoke.sh" --no-proxy || failures=$((failures + $?))

if [ "$failures" -eq 0 ]; then
    rewi_log "restore drill PASSED"
else
    rewi_log "restore drill FAILED ($failures failure(s))"
    exit 1
fi
