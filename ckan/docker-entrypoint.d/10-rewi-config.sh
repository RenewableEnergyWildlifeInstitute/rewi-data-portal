#!/bin/bash
# 10-rewi-config.sh: write the REWI configuration into ckan.ini and, on the one
# service that owns schema changes, run the database migrations.
#
# How it is run:
#   * At image build time, as `bash 10-rewi-config.sh`, so that every container
#     made from the image -- including the workers, cron and harvest consumers,
#     whose command replaces start_ckan.sh and therefore never reaches
#     /docker-entrypoint.d -- already has the full configuration baked in.
#   * At container start, sourced by ckan-base's start_ckan.sh (or ckan-dev's
#     start_ckan_development.sh) after prerun.py. This re-applies the fragments
#     (picking up the dev-only overlay directory) and runs migrations.
#
# Because start_ckan.sh *sources* this file, it must not `set -e` or leak
# variables into that shell; everything lives in rewi_* functions which are
# unset at the end. A fatal error calls `exit 1`, which stops the container so
# the orchestrator restarts it instead of serving a half-configured CKAN.
#
# Configuration contract (architecture.md section 3):
#   * Fragments /srv/app/config/ckan.ini.d/NN-<component>.ini are merged in
#     lexical (C-locale) order with `ckan config-tool -f`, so a later fragment
#     wins on a duplicate key.
#   * Values that differ per deployment are written as %(CKAN_...)s
#     placeholders; CKAN resolves them at load time from the container's
#     CKAN_* environment variables. Nothing secret is baked into the image.
#   * Scheming keys must never arrive as environment variables: scheming reads
#     its config before ckanext-envvars would apply them and silently falls
#     back to the stock form. This script refuses to start if any are set.

REWI_CONFIG_DIR="${REWI_CONFIG_DIR:-/srv/app/config/ckan.ini.d}"
# Optional overlay merged after the image's fragments. compose.dev.yaml mounts
# deploy/config/dev/ here (it sets rewi.seed.enabled; never debug = true).
REWI_EXTRA_INI_DIR="${REWI_EXTRA_INI_DIR:-/srv/app/config/ckan.ini.local.d}"
REWI_FLATTEN="${REWI_FLATTEN:-/usr/local/lib/rewi/flatten_ini.py}"
# xloader's API token, minted once and shared through the ckan_storage volume
# (see rewi_ensure_xloader_token). The ckan service re-mints it at startup
# when it no longer authenticates (e.g. after CKAN_SECRET_KEY changed); to
# rotate it by hand, delete the file and restart the ckan service.
REWI_XLOADER_TOKEN_FILE="${REWI_XLOADER_TOKEN_FILE:-/var/lib/ckan/.rewi/xloader_api_token}"
REWI_SITE_USER_TOKEN="${REWI_SITE_USER_TOKEN:-/usr/local/lib/rewi/site_user_token.py}"

rewi_log() {
    echo "[rewi-config] $*"
}

rewi_die() {
    echo "[rewi-config] FATAL: $*" >&2
    exit 1
}

# Refuse scheming settings passed through the environment (see header).
rewi_check_no_scheming_envvars() {
    local offending
    offending="$(env | grep -iE '^CKAN_{2,3}SCHEMING' | cut -d= -f1)"
    if [ -n "$offending" ]; then
        rewi_die "scheming keys must be set in ckan.ini.d fragments, not env vars: ${offending//$'\n'/ }"
    fi
}

# Merge one fragment into $CKAN_INI.
rewi_apply_fragment() {
    local fragment="$1" flat
    flat="$(mktemp /tmp/rewi-fragment.XXXXXX.ini)" || rewi_die "mktemp failed"
    if ! python3 "$REWI_FLATTEN" "$fragment" > "$flat"; then
        rm -f "$flat"
        rewi_die "cannot parse $fragment"
    fi
    if ! ckan config-tool "$CKAN_INI" -f "$flat" > /dev/null; then
        rm -f "$flat"
        rewi_die "ckan config-tool failed on $fragment"
    fi
    rm -f "$flat"
    rewi_log "applied $(basename "$fragment")"
}

# Apply every *.ini in a directory, in C-locale lexical order.
rewi_apply_dir() {
    local dir="$1" fragment
    [ -d "$dir" ] || return 0
    while IFS= read -r fragment; do
        rewi_apply_fragment "$fragment"
    done < <(find "$dir" -maxdepth 1 -type f -name '*.ini' | LC_ALL=C sort)
}

# The stock ckan.ini ships `SESSION_COOKIE_DOMAIN =` (empty). CKAN then sends
# `Domain=` on the session cookie: browsers ignore it, but Python cookie jars
# (requests, the e2e client, API scripts) never send the cookie back. Unset,
# Flask scopes the cookie to the exact host, which is what we want. A
# fragment that sets a real domain is left alone.
# Not `sed -i`: it creates its temporary file next to ckan.ini, and in the
# image /srv/app belongs to ckan-sys while the build runs as ckan, which can
# write ckan.ini but not create files beside it. Rewriting the file in place
# keeps its owner and mode.
rewi_drop_empty_cookie_domain() {
    local tmp
    tmp="$(mktemp)" || rewi_die "cannot create a temporary file"
    if sed -E '/^[[:space:]]*SESSION_COOKIE_DOMAIN[[:space:]]*=[[:space:]]*$/d' \
            "$CKAN_INI" > "$tmp" && cat "$tmp" > "$CKAN_INI"; then
        rm -f "$tmp"
    else
        rm -f "$tmp"
        rewi_die "cannot edit $CKAN_INI"
    fi
}

# debug = true loads Flask-DebugToolbar, which renders app.config (SECRET_KEY,
# JWT secrets, DB passwords) into every page (00-base.ini). ckan-dev's start
# script sets [DEFAULT] debug = true before this runs; 00-base.ini's
# [app:main] value overrides it. Refuse to serve if anything (a later
# fragment, the dev overlay) turned it back on. Also checked at build time.
rewi_check_debug_off() {
    local value
    value="$(python3 -c 'import configparser, sys
p = configparser.RawConfigParser(strict=False)
p.optionxform = str
p.read(sys.argv[1])
print(p.get("app:main", "debug", fallback="false"))' "$CKAN_INI")" \
        || rewi_die "cannot read debug from $CKAN_INI"
    case "$(echo "$value" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')" in
        true|yes|on|1)
            rewi_die "debug = $value in $CKAN_INI: debug mode exposes CKAN's secrets (Flask-DebugToolbar); set debug = false" ;;
    esac
}

# Every %(CKAN_X)s placeholder in ckan.ini must have a CKAN_X variable, or CKAN
# dies at load time with an InterpolationMissingOptionError that does not say
# which container is misconfigured. Skipped at build time (no env there).
rewi_check_placeholders() {
    local name missing=""
    while IFS= read -r name; do
        if [ -n "$name" ] && [ -z "${!name+x}" ]; then
            missing="$missing $name"
        fi
    done < <(grep -oE '%\(CKAN_[A-Za-z0-9_]+\)s' "$CKAN_INI" | sed -E 's/^%\((.*)\)s$/\1/' | LC_ALL=C sort -u)
    if [ -n "$missing" ]; then
        rewi_die "ckan.ini needs these environment variables (see deploy/.env.example):$missing"
    fi
}

# Run one migration step, failing the container if it fails.
rewi_migrate() {
    rewi_log "migrate: ckan $*"
    ckan -c "$CKAN_INI" "$@" || rewi_die "migration step failed: ckan $*"
}

# Schema migrations, in dependency order. Only the `ckan` service sets
# CKAN_RUN_MIGRATIONS=true, so workers never race it.
rewi_run_migrations() {
    # CKAN core, then every enabled plugin that ships alembic migrations
    # (activity, tracking, harvest, pages, validation, ...): in 2.11 `db
    # upgrade` without -p prints "N unapplied migrations for <plugin>" and
    # then applies them (ckan/cli/db.py, _migrate_plugins(apply=True)).
    rewi_migrate db upgrade
    # The qld-gov-au ckanext-validation fork ships no alembic migrations: its
    # `validation` table (reports, R12 history) is created by this command,
    # a SQLAlchemy create_all that skips tables which already exist. Without
    # it every resource upload fails with 'relation "validation" does not
    # exist' (seen on a fresh 2.11.6 stack).
    rewi_migrate validation init-db
    # The REWI plugins again, by name, so a plugin whose migration directory
    # went missing fails here instead of being skipped silently. Re-running an
    # applied migration set is a no-op.
    rewi_migrate db upgrade -p rewi_schemas
    rewi_migrate db upgrade -p rewi_access
    rewi_migrate db upgrade -p rewi_research
    # The Evidence Warehouse (a separate alembic environment, run as wh_owner).
    rewi_migrate rewi-warehouse upgrade
    rewi_build_stale_marts
}

# Build the insights marts when they are missing or were built from other SQL
# or thresholds (a fresh deployment, an upgrade that changed a mart, a new
# rewi.insights.min_* value), so the dashboards do not say "being prepared"
# until the 03:00 cron refresh. Up-to-date marts are left alone. Not fatal:
# the portal serves without marts, and cron retries every night.
# REWI_BUILD_MARTS_ON_START=false skips it (e.g. a huge Warehouse whose
# rebuild should not delay the start).
rewi_build_stale_marts() {
    if [ "${REWI_BUILD_MARTS_ON_START:-true}" != "true" ]; then
        rewi_log "REWI_BUILD_MARTS_ON_START is not true: not building marts"
        return 0
    fi
    rewi_log "marts: ckan rewi-insights refresh-marts --if-stale"
    ckan -c "$CKAN_INI" rewi-insights refresh-marts --if-stale \
        || rewi_log "WARNING: building the insights marts failed; the nightly refresh-marts will retry"
}

# ckanext-xloader 2.x will not submit a job until ckanext.xloader.api_token
# is set, and a token can only be minted once the database exists. So the
# migrating container mints one for CKAN's site user (site_user_token.py) and
# stores it, mode 600, on the ckan_storage volume every CKAN container mounts.
# A stored token is checked first: one signed with an old SECRET_KEY, or
# revoked, would make every xloader job fail with a redirect to the login
# page, so it is replaced. If the check itself cannot run, the token is kept.
rewi_ensure_xloader_token() {
    local dir token status
    if [ -s "$REWI_XLOADER_TOKEN_FILE" ]; then
        status=0
        python3 "$REWI_SITE_USER_TOKEN" "$CKAN_INI" --check \
            < "$REWI_XLOADER_TOKEN_FILE" > /dev/null 2>&1 || status=$?
        case "$status" in
            0) return 0 ;;
            3) rewi_log "the stored xloader API token no longer authenticates (was CKAN_SECRET_KEY changed?); minting a new one" ;;
            *) rewi_log "WARNING: could not check the xloader API token (exit $status); keeping it"
               return 0 ;;
        esac
    fi
    dir="$(dirname "$REWI_XLOADER_TOKEN_FILE")"
    if ! { mkdir -p "$dir" && chmod 700 "$dir"; }; then
        rewi_die "cannot create $dir"
    fi
    token="$(python3 "$REWI_SITE_USER_TOKEN" "$CKAN_INI" xloader 2>/dev/null | tail -n 1)"
    [ -n "$token" ] || rewi_die "could not mint the xloader API token"
    if ! { (umask 077 && printf '%s\n' "$token" > "$REWI_XLOADER_TOKEN_FILE.tmp") \
            && mv "$REWI_XLOADER_TOKEN_FILE.tmp" "$REWI_XLOADER_TOKEN_FILE"; }; then
        rewi_die "cannot write $REWI_XLOADER_TOKEN_FILE"
    fi
    rewi_log "minted the xloader API token ($REWI_XLOADER_TOKEN_FILE)"
}

# Every CKAN container: copy the shared token into this container's ckan.ini.
# A worker started before the ckan service ever ran only warns; compose makes
# workers wait for a healthy ckan, so in practice the file exists.
rewi_apply_xloader_token() {
    local token
    if [ ! -s "$REWI_XLOADER_TOKEN_FILE" ]; then
        rewi_log "WARNING: $REWI_XLOADER_TOKEN_FILE is missing; xloader cannot submit jobs until the ckan service has started once"
        return 0
    fi
    token="$(head -n 1 "$REWI_XLOADER_TOKEN_FILE")"
    ckan config-tool "$CKAN_INI" "ckanext.xloader.api_token=$token" > /dev/null \
        || rewi_die "cannot write ckanext.xloader.api_token into $CKAN_INI"
}

rewi_main() {
    [ -n "$CKAN_INI" ] || rewi_die "CKAN_INI is not set"
    [ -f "$REWI_FLATTEN" ] || rewi_die "missing helper $REWI_FLATTEN"

    if [ "${REWI_BUILD_TIME:-false}" != "true" ]; then
        rewi_check_no_scheming_envvars
    fi

    rewi_apply_dir "$REWI_CONFIG_DIR"
    rewi_apply_dir "$REWI_EXTRA_INI_DIR"
    rewi_drop_empty_cookie_domain
    rewi_check_debug_off

    if [ "${REWI_BUILD_TIME:-false}" = "true" ]; then
        rewi_log "build time: configuration baked, skipping checks and migrations"
        return 0
    fi

    rewi_check_placeholders

    if [ "${CKAN_RUN_MIGRATIONS:-false}" = "true" ]; then
        rewi_run_migrations
        rewi_log "migrations complete"
        rewi_ensure_xloader_token
    else
        rewi_log "CKAN_RUN_MIGRATIONS is not true: skipping migrations"
    fi
    rewi_apply_xloader_token
}

rewi_main

unset -f rewi_log rewi_die rewi_check_no_scheming_envvars rewi_apply_fragment \
    rewi_apply_dir rewi_drop_empty_cookie_domain rewi_check_debug_off \
    rewi_check_placeholders \
    rewi_migrate rewi_run_migrations rewi_build_stale_marts \
    rewi_ensure_static_pages \
    rewi_ensure_xloader_token rewi_apply_xloader_token rewi_main
unset REWI_CONFIG_DIR REWI_EXTRA_INI_DIR REWI_FLATTEN REWI_XLOADER_TOKEN_FILE \
    REWI_SITE_USER_TOKEN
