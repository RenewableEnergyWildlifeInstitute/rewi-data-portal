#!/bin/sh
# run-job.sh JOB_NAME COMMAND [ARGS...]
#
# Runs one scheduled job and reports it to healthchecks.io, so a job that stops
# running or starts failing raises an alert (architecture.md section 12.4)
# instead of failing silently in a log nobody reads.
#
# The ping URL comes from HC_URL_<JOB_NAME upper-cased>, e.g. HC_URL_HARVEST_RUN.
# If it is unset the job still runs; monitoring is optional per job.
#
# Pings follow the healthchecks.io protocol: <url>/start before, then
# <url>/<exit status> after (0 = success). A failed ping never fails the job.
# The job's exit status is returned unchanged, so supercronic logs real failures.
#
# Used by deploy/cron/crontab (inside ckan-cron) and by deploy/bin/hc-run.sh
# (host systemd units), so both paths report the same way.

set -u

if [ "$#" -lt 2 ]; then
    echo "usage: run-job.sh JOB_NAME COMMAND [ARGS...]" >&2
    exit 64
fi

job="$1"
shift
case "$job" in
    ''|*[!A-Za-z0-9_-]*)
        echo "run-job.sh: job name must match [A-Za-z0-9_-]+, got '$job'" >&2
        exit 64
        ;;
esac

var="HC_URL_$(echo "$job" | tr '[:lower:]-' '[:upper:]_')"
eval "hc_url=\${$var:-}"

ping() {
    [ -n "$hc_url" ] || return 0
    if command -v curl >/dev/null 2>&1; then
        curl -fsS -m 10 --retry 3 -o /dev/null "$hc_url/$1" || true
    else
        wget -q -T 10 -t 3 -O /dev/null "$hc_url/$1" || true
    fi
}

echo "[run-job] $job: starting: $*"
ping start
"$@"
status=$?
ping "$status"
echo "[run-job] $job: finished with status $status"
exit "$status"
