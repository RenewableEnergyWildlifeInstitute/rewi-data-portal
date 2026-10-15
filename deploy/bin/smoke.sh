#!/bin/bash
# smoke.sh [--no-proxy]: post-deploy checks for a running stack.
#
# Used by `make up` / `make upgrade` (after `docker compose up --wait`) and by
# restore-test.sh. Each check prints PASS/FAIL; the exit status is the number
# of failures (0 = healthy), capped at 125.
#   1. every running service that defines a healthcheck reports healthy;
#   2. CKAN answers /api/3/action/status_show (inside the ckan container);
#   3. the Warehouse database has PostGIS (as wh_owner, as the spec checks);
#   4. unless --no-proxy: the same status_show through Caddy on 443, with the
#      certificate verified unless PORTAL_DOMAIN is localhost.
set -uo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

check_proxy=true
[ "${1:-}" = --no-proxy ] && check_proxy=false
failures=0

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; failures=$((failures + 1)); }

check_health() {
    local line name health unhealthy=0
    while IFS=$'\t' read -r name health; do
        [ -n "$name" ] || continue
        case "$health" in
            healthy|"") ;;
            *) fail "service $name is $health"; unhealthy=1 ;;
        esac
    done < <(rewi_compose ps --format '{{.Service}}\t{{.Health}}')
    [ "$unhealthy" -eq 0 ] && pass "all services with a healthcheck are healthy"
}

check_ckan() {
    local out
    out="$(rewi_compose exec -T ckan wget -q -O - http://127.0.0.1:5000/api/3/action/status_show 2>&1)"
    if printf '%s' "$out" | grep -q '"success": *true'; then
        pass "ckan status_show: $(printf '%s' "$out" | grep -oE '"ckan_version": *"[^"]*"')"
    else
        fail "ckan status_show: ${out:0:200}"
    fi
}

check_postgis() {
    local out
    if out="$(rewi_compose exec -T db psql -X -U wh_owner -d rewi_evidence -tAc 'select postgis_version()' 2>&1)" \
        && [ -n "$out" ]; then
        pass "rewi_evidence postgis_version() = $out"
    else
        fail "postgis_version() as wh_owner: $out"
    fi
}

check_proxy_tls() {
    # REWI_SMOKE_HTTPS_PORT: only for test harnesses that remap 443.
    local domain insecure=() out port="${REWI_SMOKE_HTTPS_PORT:-443}"
    domain="${PORTAL_DOMAIN:-$(rewi_env_value PORTAL_DOMAIN)}"
    [ -n "$domain" ] || { fail "PORTAL_DOMAIN unknown"; return; }
    [ "$domain" = localhost ] && insecure=(-k)
    out="$(curl -fsS "${insecure[@]}" -m 20 --resolve "$domain:$port:127.0.0.1" \
        "https://$domain:$port/api/3/action/status_show" 2>&1)"
    if printf '%s' "$out" | grep -q '"success": *true'; then
        pass "https://$domain/ through the proxy"
    else
        fail "https://$domain/ through the proxy: ${out:0:200}"
    fi
}

check_health
check_ckan
check_postgis
$check_proxy && check_proxy_tls

if [ "$failures" -eq 0 ]; then
    rewi_log "all checks passed"
else
    rewi_log "$failures check(s) failed"
fi
exit $(( failures > 125 ? 125 : failures ))
