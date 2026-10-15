#!/bin/bash
# lib.sh: shared helpers for the host-side scripts in deploy/bin (sourced).
#
# The one place that decides which compose files make up an environment, so
# the Makefile, the systemd units and every script agree:
#   REWI_ENV=prod     deploy/compose.yaml                       (default)
#   REWI_ENV=staging  + deploy/compose.staging.yaml
#   REWI_ENV=dev      + deploy/compose.dev.yaml
# COMPOSE_PROJECT_NAME (from the environment or deploy/.env) selects the
# project; restore-test.sh overrides it to get a throwaway stack.
# Optional:
#   REWI_ENV_FILE             env file instead of deploy/.env
#   REWI_COMPOSE_EXTRA_FILES  space-separated extra compose files appended
#                             last (a host-local override, a test harness)

REWI_DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REWI_ENV="${REWI_ENV:-prod}"
REWI_ENV_FILE="${REWI_ENV_FILE:-$REWI_DEPLOY_DIR/.env}"
# Exported for compose interpolation: the backup service mounts this file.
export REWI_ENV_FILE

rewi_log() {
    echo "[$(basename "$0")] $*"
}

rewi_die() {
    echo "[$(basename "$0")] FATAL: $*" >&2
    exit 1
}

# The -f arguments for $REWI_ENV.
rewi_compose_files() {
    local files=(-f "$REWI_DEPLOY_DIR/compose.yaml")
    case "$REWI_ENV" in
        prod) ;;
        staging) files+=(-f "$REWI_DEPLOY_DIR/compose.staging.yaml") ;;
        dev) files+=(-f "$REWI_DEPLOY_DIR/compose.dev.yaml") ;;
        *) rewi_die "REWI_ENV must be prod, staging or dev (got '$REWI_ENV')" ;;
    esac
    local extra
    for extra in ${REWI_COMPOSE_EXTRA_FILES:-}; do
        files+=(-f "$extra")
    done
    printf '%s\n' "${files[@]}"
}

# docker compose for this deployment, from any working directory.
rewi_compose() {
    local files=()
    mapfile -t files < <(rewi_compose_files)
    docker compose --project-directory "$REWI_DEPLOY_DIR" --env-file "$REWI_ENV_FILE" \
        "${files[@]}" "$@"
}

# Read one KEY=value from deploy/.env without sourcing it (the file is not
# shell syntax in general, and sourcing would export every secret). Prints
# the value with surrounding quotes removed, or nothing.
rewi_env_value() {
    local key="$1" file="${2:-$REWI_ENV_FILE}" line value
    [ -f "$file" ] || return 0
    line="$(grep -E "^[[:space:]]*${key}=" "$file" | tail -n 1)" || return 0
    value="${line#*=}"
    value="${value%\"}"; value="${value#\"}"
    value="${value%\'}"; value="${value#\'}"
    printf '%s' "$value"
}

rewi_require_env_file() {
    [ -f "$REWI_ENV_FILE" ] \
        || rewi_die "$REWI_ENV_FILE is missing: deploy/bin/init-env.sh <domain>, or cp deploy/.env.example deploy/.env && make secrets"
}
