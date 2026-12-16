#!/bin/bash
# check-db-passwords.sh: fail fast when the database roles' passwords no
# longer match deploy/.env.
#
# Postgres takes its role passwords from deploy/.env only once, when the
# pg_data volume is first initialised. A deploy/.env recreated later (a fresh
# clone or `git clean -fdx` next to an old volume, init-env.sh run again)
# holds new random secrets that the cluster has never seen, and every service
# then fails with "password authentication failed". `make up` runs this as
# soon as the db service is healthy, before anything else starts.
#
# Logs in over TCP, as the services do, with the passwords in the db
# container's own environment (compose passes it deploy/.env), so no secret
# appears on the host's command line.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# role:VARIABLE, every login role whose password comes from deploy/.env.
roles=(
    postgres:POSTGRES_PASSWORD
    ckan:CKAN_DB_PASSWORD
    datastore_rw:DATASTORE_RW_PASSWORD
    datastore_ro:DATASTORE_RO_PASSWORD
    wh_owner:WH_OWNER_PASSWORD
    wh_loader:WH_LOADER_PASSWORD
    wh_mart:WH_MART_PASSWORD
    wh_dossier:WH_DOSSIER_PASSWORD
    wh_app:WH_APP_PASSWORD
    wh_trainer:WH_TRAINER_PASSWORD
    wh_provisioner:WH_PROVISIONER_PASSWORD
)

stale=()
for pair in "${roles[@]}"; do
    role="${pair%%:*}" var="${pair#*:}"
    # Only an authentication failure counts: a role without CONNECT on the
    # postgres database still proves its password by getting that far.
    # shellcheck disable=SC2016  # expanded inside the container
    out="$(rewi_compose exec -T -e ROLE="$role" -e VAR="$var" db sh -c \
        'PGPASSWORD="$(printenv "$VAR")" psql -X -h db -U "$ROLE" -d postgres -tAc "select 1"' \
        2>&1)" || true
    if grep -q 'password authentication failed' <<<"$out"; then
        stale+=("$role ($var)")
    fi
done

if [ "${#stale[@]}" -gt 0 ]; then
    {
        echo "[$(basename "$0")] FATAL: the database rejects the passwords in deploy/.env for:"
        printf '    %s\n' "${stale[@]}"
        cat <<'EOF'
The pg_data volume was initialised with an earlier deploy/.env; Postgres keeps
the passwords it was first given. Either
    make db-bootstrap REWI_ENV=<env>    # keep the data, set every role to deploy/.env
or, on a dev machine whose data you can lose,
    make down REWI_ENV=dev && docker volume rm <project>_pg_data
then run make up again. See docs/maintainer/install.md#troubleshooting.
EOF
    } >&2
    exit 1
fi
rewi_log "database passwords match deploy/.env"
