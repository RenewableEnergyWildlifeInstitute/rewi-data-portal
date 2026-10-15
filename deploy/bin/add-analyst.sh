#!/bin/bash
# add-analyst.sh NAME [--valid-until YYYY-MM-DD] | --revoke NAME | --list
#
# Manages named Warehouse analyst logins (architecture.md 1.4): role
# wha_<NAME>, a member of the NOLOGIN group wh_analyst, which may SELECT every
# schema of rewi_evidence (the R3 "superuser query"; grants come from the
# warehouse migrations). Never used by any web process.
#
# The password is generated here, set through a psql variable (it never
# appears on a command line or in the server log), and printed once. Analysts
# connect through an SSH tunnel; Postgres has no published port, so the
# tunnel targets the db container's address on the docker network.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
    echo "usage: add-analyst.sh NAME [--valid-until YYYY-MM-DD]" >&2
    echo "       add-analyst.sh --revoke NAME" >&2
    echo "       add-analyst.sh --list" >&2
    exit 64
}

psql_db() {
    rewi_compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U postgres -d rewi_evidence "$@"
}

valid_name() {
    [[ "$1" =~ ^[a-z][a-z0-9_]{0,39}$ ]] \
        || rewi_die "NAME must be lower-case letters, digits or _ (max 40), starting with a letter"
}

list_analysts() {
    psql_db -c "SELECT r.rolname AS login, r.rolvaliduntil AS valid_until,
                       r.rolconnlimit AS conn_limit
                FROM pg_roles r
                JOIN pg_auth_members m ON m.member = r.oid
                JOIN pg_roles g ON g.oid = m.roleid AND g.rolname = 'wh_analyst'
                ORDER BY 1"
}

revoke_analyst() {
    local role="wha_$1"
    psql_db -v role="$role" <<'SQL'
SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') AS present \gset
\if :present
SELECT count(pg_terminate_backend(pid)) AS terminated FROM pg_stat_activity WHERE usename = :'role' \gset
\echo terminated :terminated session(s) of :role
DROP ROLE :"role";
\echo dropped :role
\else
\echo no such role :role
\endif
SQL
}

add_analyst() {
    local role="wha_$1" valid_until="${2:-infinity}" password
    if [ "$valid_until" != infinity ]; then
        [[ "$valid_until" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || rewi_die "--valid-until needs YYYY-MM-DD"
    fi
    password="$(openssl rand -hex 24)"
    # The password travels on stdin as a psql variable assignment.
    {
        printf '\\set pw %s\n' "$password"
        cat <<'SQL'
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') AS create_it \gset
\if :create_it
CREATE ROLE :"role" LOGIN PASSWORD :'pw' IN ROLE wh_analyst CONNECTION LIMIT 3 VALID UNTIL :'valid_until';
\else
ALTER ROLE :"role" WITH LOGIN PASSWORD :'pw' CONNECTION LIMIT 3 VALID UNTIL :'valid_until';
GRANT wh_analyst TO :"role";
\endif
-- Analysts read; long ad-hoc queries are fine, idle transactions are not.
ALTER ROLE :"role" SET default_transaction_read_only = on;
ALTER ROLE :"role" SET idle_in_transaction_session_timeout = '15min';
SQL
    } | psql_db -v role="$role" -v valid_until="$valid_until"

    local container ip
    container="$(rewi_compose ps -q db)"
    ip="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "$container" | awk '{print $1}')"
    cat <<MSG

Analyst login created (shown once; send it over a secure channel):
  user:     $role
  password: $password
  database: rewi_evidence
  valid:    until $valid_until
Connect through an SSH tunnel to the portal VM, e.g.
  ssh -N -L 15432:${ip:-<db container ip>}:5432 <you>@<portal host>
  psql "host=127.0.0.1 port=15432 dbname=rewi_evidence user=$role"
(The db container's address can change when it is recreated; re-check with
 docker inspect.)
MSG
}

[ "$#" -ge 1 ] || usage
case "$1" in
    --list) list_analysts ;;
    --revoke)
        [ "$#" -eq 2 ] || usage
        valid_name "$2"
        revoke_analyst "$2"
        ;;
    -*) usage ;;
    *)
        valid_name "$1"
        if [ "$#" -eq 1 ]; then
            add_analyst "$1"
        elif [ "$#" -eq 3 ] && [ "$2" = --valid-until ]; then
            add_analyst "$1" "$3"
        else
            usage
        fi
        ;;
esac
