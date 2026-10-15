#!/bin/sh
# lib.sh: helpers shared by backup.sh and restore.sh (sourced, POSIX sh).
#
# Snapshot layout (one backup run = several restic snapshots sharing a tag):
#   /<db>.pgdump      pg_dump -Fc --create of ckan, datastore, rewi_evidence
#   /globals.sql      pg_dumpall --globals-only (roles, role settings)
#   /data/ckan_storage, /data/models, /data/env   files (one snapshot)
#   /manifest.json    row counts, written LAST: its presence marks the run
#                     complete, so a restore never mixes runs.
# Every snapshot carries the tags "rewi" and "run-<UTC timestamp>". Retention
# groups by host and path (restic's default), so each kind of snapshot keeps
# its own 30 daily / 12 weekly / 12 monthly history.

REWI_TAG=rewi
# Used by backup.sh and restore.sh, which source this file.
# shellcheck disable=SC2034
REWI_DATABASES="${REWI_BACKUP_DATABASES:-ckan datastore rewi_evidence}"

log() {
    echo "[$(date -u +%H:%M:%S)] $*"
}

die() {
    echo "FATAL: $*" >&2
    exit 1
}

# require_env VAR...: fail fast with the variable's name rather than letting
# restic or psql fail later with a less obvious message.
require_env() {
    for _var in "$@"; do
        eval "_val=\${$_var:-}"
        [ -n "$_val" ] || die "$_var is not set (see deploy/.env.example)"
    done
}

# The db container may still be starting when a timer fires after a reboot.
wait_for_db() {
    _tries=0
    until pg_isready -q -h "${PGHOST:-db}" -U "${PGUSER:-postgres}"; do
        _tries=$((_tries + 1))
        [ "$_tries" -lt 30 ] || die "database ${PGHOST:-db} not ready after 60 s"
        sleep 2
    done
}

# restic with the options every call shares. A stale lock from a killed run
# is waited on rather than failing immediately.
rr() {
    restic --retry-lock 30m "$@"
}

# The run tag of the newest complete backup (newest manifest), or of a run
# named explicitly ("run-20261014T020000Z" or "latest").
resolve_run() {
    _want="${1:-latest}"
    if [ "$_want" != latest ]; then
        echo "$_want"
        return 0
    fi
    _run="$(rr snapshots --json --tag "$REWI_TAG" --path /manifest.json --latest 1 \
        | jq -r '[.[] | {time, tags}] | sort_by(.time) | last | .tags // [] | map(select(startswith("run-"))) | first // empty')"
    [ -n "$_run" ] || die "no complete backup (manifest.json) found in $RESTIC_REPOSITORY"
    echo "$_run"
}

# Print one stdin-backed file of a run to stdout.
dump_file() {
    _run="$1"
    _file="$2"
    rr dump --tag "$_run" --path "/$_file" latest "/$_file"
}
