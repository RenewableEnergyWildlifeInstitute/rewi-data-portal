#!/bin/sh
# restore.sh: restore one complete backup run into the current compose project.
#
# Runs inside the `restore` container (deploy/compose.yaml, profile restore),
# which mounts ckan_storage and models read-write. It is driven by
# deploy/bin/restore.sh (production restore, interactive) and
# deploy/bin/restore-test.sh (quarterly drill into a throwaway project); those
# scripts stop the CKAN services first and rebuild the Solr index after.
#
# Usage: restore.sh all [RUN]       databases + files (needs REWI_RESTORE_CONFIRM=yes)
#        restore.sh databases [RUN] databases only    (needs REWI_RESTORE_CONFIRM=yes)
#        restore.sh manifest [RUN]  print the run's manifest.json
#        restore.sh runs            list complete runs (newest last)
# RUN is a run tag such as run-20261014T020000Z, or "latest" (the default):
# the newest run whose manifest exists, i.e. the newest complete backup.
#
# Every database is dropped and recreated from its dump (pg_restore --create
# restores the database's owner, ACLs and settings too). Roles come back from
# globals.sql first: initdb created the roles, so their CREATE ROLE lines are
# skipped, and the ALTER ROLE lines that follow re-apply the backed-up
# attributes and password hashes.

set -eu
# shellcheck source=deploy/backup/lib.sh
. /usr/local/lib/rewi-backup/lib.sh

require_confirmation() {
    [ "${REWI_RESTORE_CONFIRM:-}" = yes ] \
        || die "this overwrites databases and files; set REWI_RESTORE_CONFIRM=yes"
}

# Roles first, so the databases' owners and grants resolve. initdb already
# created the REWI roles in a fresh cluster, so their bare "CREATE ROLE x;"
# lines are dropped (the ALTER ROLE that pg_dumpall emits next still applies
# the backed-up attributes and password hash). Everything else must succeed.
restore_globals() {
    _run="$1"
    _existing="$(psql -X -d postgres -tAc \
        "SELECT string_agg(quote_ident(rolname), ' ') FROM pg_roles")"
    log "restore roles (globals.sql)"
    dump_file "$_run" globals.sql \
        | awk -v existing=" $_existing " '
            /^CREATE ROLE [^ ;]+;$/ {
                name = $3; sub(/;$/, "", name)
                if (index(existing, " " name " ")) next
            }
            { print }' \
        | psql -X -q -v ON_ERROR_STOP=1 -d postgres > /dev/null
}

restore_db() {
    _run="$1"
    _db="$2"
    log "restore database $_db"
    psql -X -q -v ON_ERROR_STOP=1 -d postgres \
        -c "DROP DATABASE IF EXISTS \"$_db\" WITH (FORCE)"
    dump_file "$_run" "$_db.pgdump" \
        | pg_restore --create --exit-on-error -d postgres
}

# Empty a volume's contents (not the mount point itself), then restore it.
restore_files() {
    _run="$1"
    for _dir in /data/ckan_storage /data/models; do
        [ -d "$_dir" ] || die "$_dir is not mounted"
        log "restore $_dir"
        find "$_dir" -mindepth 1 -delete
        rr restore latest --tag "$_run,files" --target / --include "$_dir"
    done
}

list_runs() {
    rr snapshots --json --tag "$REWI_TAG" --path /manifest.json \
        | jq -r 'sort_by(.time) | .[] | "\(.time)  \(.tags | map(select(startswith("run-"))) | first)"'
}

main() {
    require_env RESTIC_REPOSITORY RESTIC_PASSWORD
    _cmd="${1:-all}"
    case "$_cmd" in
        runs)
            list_runs
            return
            ;;
        manifest)
            dump_file "$(resolve_run "${2:-latest}")" manifest.json
            return
            ;;
        all|databases) ;;
        *)
            die "unknown command '$_cmd' (all | databases | manifest | runs)"
            ;;
    esac

    require_confirmation
    require_env PGPASSWORD
    wait_for_db
    _run="$(resolve_run "${2:-latest}")"
    log "restoring $_run from $RESTIC_REPOSITORY"
    restore_globals "$_run"
    for db in $REWI_DATABASES; do
        restore_db "$_run" "$db"
    done
    if [ "$_cmd" = all ]; then
        restore_files "$_run"
    fi
    log "restore of $_run complete; manifest:"
    dump_file "$_run" manifest.json
    echo
}

main "$@"
