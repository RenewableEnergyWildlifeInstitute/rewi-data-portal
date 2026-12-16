#!/bin/bash
# db-bootstrap.sh: re-apply deploy/postgres/initdb/*.sql to a running cluster.
#
# The postgres entrypoint runs those scripts only once, on an empty volume.
# They are written to be idempotent, so running them again is how to:
#   * rotate a role password (change it in deploy/.env, `make up` so the db
#     container sees it, then run this);
#   * recover after deploy/.env was recreated next to an existing pg_data
#     volume, the case check-db-passwords.sh stops `make up` for;
#   * bootstrap a cluster restored from elsewhere or recreated on the PG16
#     fallback image (architecture.md 1.2);
#   * add the *_test databases to an existing dev cluster.
# Runs as the cluster superuser inside the db container, whose environment
# holds the role passwords the scripts read with \getenv.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

for script in "$REWI_DEPLOY_DIR"/postgres/initdb/*.sql; do
    name="$(basename "$script")"
    rewi_log "applying $name"
    rewi_compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres \
        -f "/docker-entrypoint-initdb.d/$name"
done
# The entrypoint sets the superuser's password itself, on the first start
# only, so the scripts above leave it alone: set it here too. (psql expands
# :'pw' only in input it reads, not in -c.)
rewi_log "setting the postgres password"
rewi_compose exec -T db sh -c \
    "echo \"ALTER ROLE postgres PASSWORD :'pw';\" | psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres -v pw=\"\$POSTGRES_PASSWORD\""
"$REWI_DEPLOY_DIR/bin/check-db-passwords.sh"
rewi_log "done"
