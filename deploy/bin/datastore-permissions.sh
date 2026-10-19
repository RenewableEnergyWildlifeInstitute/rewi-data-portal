#!/bin/bash
# datastore-permissions.sh [--test]: apply CKAN's DataStore permission SQL as
# superuser.
#
# `ckan datastore set-permissions` prints SQL that must run as a superuser:
# besides the grants for datastore_rw/datastore_ro it revokes CONNECT on the
# ckan database, which only its owner or a superuser may do. ckan-base's
# prerun.py would run it as the *write* user (which fails here, and is why the
# config uses CKAN_DATASTORE_RW_URL rather than CKAN_DATASTORE_WRITE_URL; see
# 00-base.ini). So `make up` and `make upgrade` pipe it into psql as postgres,
# the way the CKAN docs describe. Idempotent.
#
# --test (dev overlay only, used by `make test`): the same for ckan_test /
# datastore_test. The SQL also creates populate_full_text_trigger(), without
# which every datastore_create in the pytest-ckan suite fails. It is rendered
# in a throwaway ckan container whose CKAN_TEST_* URLs are promoted the way
# rewi-test.sh does, with migrations off, so the real databases are untouched.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [ "${1:-}" = --test ]; then
    [ "$REWI_ENV" = dev ] || rewi_die "--test needs REWI_ENV=dev (compose.dev.yaml defines CKAN_TEST_*)"
    # shellcheck disable=SC2016  # expanded inside the container
    render='set +e
for v in SQLALCHEMY_URL DATASTORE_RW_URL DATASTORE_RO_URL; do
    t="CKAN_TEST_$v"; export "CKAN_$v=${!t}"
done
. /docker-entrypoint.d/10-rewi-config.sh > /dev/null 2>&1
exec ckan -c /srv/app/ckan.ini datastore set-permissions 2> /dev/null'
    sql="$(rewi_compose run --rm --no-deps -T -e CKAN_RUN_MIGRATIONS=false ckan bash -c "$render")"
    printf '%s\n' "$sql" | grep -q 'datastore_test' \
        || rewi_die "set-permissions for the test databases did not name datastore_test"
else
    sql="$(rewi_compose exec -T ckan ckan -c /srv/app/ckan.ini datastore set-permissions)"
fi
[ -n "$sql" ] || rewi_die "ckan datastore set-permissions printed nothing"
printf '%s\n' "$sql" \
    | rewi_compose exec -T db psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres > /dev/null
rewi_log "datastore permissions applied${1:+ ($1)}"
