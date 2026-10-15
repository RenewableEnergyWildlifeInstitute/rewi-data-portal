#!/bin/bash
# datastore-permissions.sh: apply CKAN's DataStore permission SQL as superuser.
#
# `ckan datastore set-permissions` prints SQL that must run as a superuser:
# besides the grants for datastore_rw/datastore_ro it revokes CONNECT on the
# ckan database, which only its owner or a superuser may do. ckan-base's
# prerun.py would run it as the *write* user (which fails here, and is why the
# config uses CKAN_DATASTORE_RW_URL rather than CKAN_DATASTORE_WRITE_URL; see
# 00-base.ini). So `make up` and `make upgrade` pipe it into psql as postgres,
# the way the CKAN docs describe. Idempotent.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

sql="$(rewi_compose exec -T ckan ckan -c /srv/app/ckan.ini datastore set-permissions)"
[ -n "$sql" ] || rewi_die "ckan datastore set-permissions printed nothing"
printf '%s\n' "$sql" \
    | rewi_compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres > /dev/null
rewi_log "datastore permissions applied"
