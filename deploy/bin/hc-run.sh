#!/bin/bash
# hc-run.sh JOB_NAME COMMAND [ARGS...]: run a host-scheduled job with a
# healthchecks.io ping (architecture.md 12.4). Used by deploy/systemd/*.service.
#
# Same protocol and URL naming as deploy/cron/run-job.sh (which it delegates
# to): HC_URL_<JOB_NAME upper-cased>. systemd does not read deploy/.env, so
# the URL is looked up there when it is not already in the environment.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[ "$#" -ge 2 ] || rewi_die "usage: hc-run.sh JOB_NAME COMMAND [ARGS...]"
var="HC_URL_$(echo "$1" | tr '[:lower:]-' '[:upper:]_')"
if [ -z "${!var:-}" ]; then
    export "$var=$(rewi_env_value "$var")"
fi
exec "$REWI_DEPLOY_DIR/cron/run-job.sh" "$@"
