#!/bin/sh
# backup.sh: nightly backup of the REWI portal (architecture.md 12.2).
#
# Runs inside the transient `backup` container (deploy/compose.yaml, profile
# batch), started at 02:00 UTC by deploy/systemd/rewi-backup.timer:
#   1. pg_dump -Fc --create of each database, streamed straight into restic
#      (no local disk needed; restic records the dump's exit status, so a
#      failed dump fails the snapshot instead of storing a truncated file);
#   2. pg_dumpall --globals-only (roles, so a restore into an empty cluster
#      gets owners and grants back);
#   3. the ckan_storage volume (filestore + evidence_archive), the models
#      volume and deploy/.env;
#   4. a manifest of row counts, used by deploy/bin/restore-test.sh to prove a
#      restore is complete;
#   5. retention: 30 daily, 12 weekly, 12 monthly; prune once a week.
# Solr is not backed up: `ckan search-index rebuild` recreates it.
#
# Usage: backup.sh            full backup (the container's default command)
#        backup.sh init       initialise the repository (once)
#        backup.sh snapshots  list snapshots
#        backup.sh check      verify repository structure and 5% of the data

set -eu
# shellcheck source=deploy/backup/lib.sh
. /usr/local/lib/rewi-backup/lib.sh

RUN_TAG="run-$(date -u +%Y%m%dT%H%M%SZ)"
RESTIC_HOST="${RESTIC_HOST:-rewi-portal}"

backup_db() {
    _db="$1"
    log "dump database $_db"
    rr backup --host "$RESTIC_HOST" --tag "$REWI_TAG,$RUN_TAG,db" \
        --stdin-filename "$_db.pgdump" \
        --stdin-from-command -- pg_dump -Fc --create -d "$_db"
}

backup_globals() {
    log "dump cluster globals"
    rr backup --host "$RESTIC_HOST" --tag "$REWI_TAG,$RUN_TAG,globals" \
        --stdin-filename globals.sql \
        --stdin-from-command -- pg_dumpall --globals-only
}

backup_files() {
    _paths=""
    for _p in /data/ckan_storage /data/models /data/env; do
        if [ -e "$_p" ]; then
            _paths="$_paths $_p"
        else
            log "warning: $_p is not mounted; skipped"
        fi
    done
    [ -n "$_paths" ] || die "no file paths to back up"
    log "back up files:$_paths"
    # shellcheck disable=SC2086
    rr backup --host "$RESTIC_HOST" --tag "$REWI_TAG,$RUN_TAG,files" \
        --one-file-system $_paths
}

# count DB SQL: one integer, or -1 when the table does not exist yet (a fresh
# Warehouse before its first migration), so the manifest is always valid JSON.
count() {
    _db="$1"
    _table="$2"
    _where="${3:-true}"
    _exists="$(psql -X -d "$_db" -tAc "SELECT to_regclass('$_table') IS NOT NULL")"
    if [ "$_exists" = t ]; then
        psql -X -d "$_db" -tAc "SELECT count(*) FROM $_table WHERE $_where"
    else
        echo -1
    fi
}

# Files in the filestore and evidence archive. webassets/ is excluded: CKAN
# regenerates it on every start, so it would never match after a restore.
count_files() {
    if [ -d /data/ckan_storage ]; then
        find /data/ckan_storage -type f -not -path '/data/ckan_storage/webassets/*' | wc -l
    else
        echo -1
    fi
}

write_manifest() {
    _manifest="$(mktemp)"
    jq -n \
        --arg run "$RUN_TAG" \
        --arg created "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        --arg server "$(psql -X -d postgres -tAc 'SHOW server_version')" \
        --argjson packages "$(count ckan public.package "state <> 'deleted'")" \
        --argjson resources "$(count ckan public.resource "state <> 'deleted'")" \
        --argjson users "$(count ckan public.\"user\" "state <> 'deleted'")" \
        --argjson groups "$(count ckan public.\"group\" "state <> 'deleted'")" \
        --argjson activities "$(count ckan public.activity)" \
        --argjson load_runs "$(count rewi_evidence lineage.load_run)" \
        --argjson files "$(count_files)" \
        '{run: $run, created: $created, server_version: $server,
          counts: {packages: $packages, resources: $resources, users: $users,
                   groups: $groups, activities: $activities,
                   load_runs: $load_runs, files: $files}}' > "$_manifest"
    log "manifest: $(jq -c .counts "$_manifest")"
    rr backup --host "$RESTIC_HOST" --tag "$REWI_TAG,$RUN_TAG,manifest" \
        --stdin-filename manifest.json --stdin < "$_manifest"
    rm -f "$_manifest"
}

apply_retention() {
    _prune=""
    if [ "$(date -u +%u)" = "${RESTIC_PRUNE_WEEKDAY:-7}" ]; then
        _prune="--prune"
    fi
    log "retention: keep 30 daily, 12 weekly, 12 monthly ${_prune:+(and prune)}"
    # shellcheck disable=SC2086
    rr forget --host "$RESTIC_HOST" --tag "$REWI_TAG" \
        --keep-daily 30 --keep-weekly 12 --keep-monthly 12 $_prune
}

ensure_repo() {
    # restic exits 10 when the repository does not exist (>= 0.17).
    set +e
    rr cat config > /dev/null 2>&1
    _rc=$?
    set -e
    case "$_rc" in
        0) ;;
        10) die "repository $RESTIC_REPOSITORY does not exist; run 'make backup-init' once" ;;
        *) die "cannot open repository $RESTIC_REPOSITORY (restic exit $_rc; wrong password or credentials?)" ;;
    esac
}

main() {
    require_env RESTIC_REPOSITORY RESTIC_PASSWORD PGPASSWORD
    case "${1:-backup}" in
        init)
            rr init
            return
            ;;
        snapshots)
            rr snapshots --tag "$REWI_TAG"
            return
            ;;
        check)
            rr check --read-data-subset 5%
            return
            ;;
        backup) ;;
        *)
            die "unknown command '$1' (backup | init | snapshots | check)"
            ;;
    esac

    ensure_repo
    wait_for_db
    log "backup $RUN_TAG to $RESTIC_REPOSITORY as host $RESTIC_HOST"
    for db in $REWI_DATABASES; do
        backup_db "$db"
    done
    backup_globals
    backup_files
    write_manifest
    apply_retention
    log "backup $RUN_TAG complete"
}

main "$@"
