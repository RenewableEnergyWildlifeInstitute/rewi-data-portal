# syntax=docker/dockerfile:1
#
# rewi/ckan -- the one CKAN image for the REWI portal (architecture.md section 3).
#
# Every long-running CKAN process runs from this image in its own container
# (web, ckan-worker, ckan-worker-evidence, ckan-cron, harvest-gather,
# harvest-fetch). ckan-base 2.11 has no supervisord, and one process per
# container gives each its own memory limit and restart policy.
#
# Build context is ckan/:
#     docker build -t rewi/ckan:$(git rev-parse --short HEAD) ckan
# Development variant (same layers on top of ckan-dev; used by
# deploy/compose.dev.yaml, adds pytest and the auto-reloading dev server):
#     docker build --build-arg CKAN_BASE_IMAGE=ckan/ckan-dev:2.11.6-py3.10 -t rewi/ckan-dev:local ckan

# Pinned by digest; Renovate (renovate.json) bumps tag and digest together.
ARG CKAN_BASE_IMAGE=ckan/ckan-base:2.11.6-py3.10@sha256:fc040c5b1e6e04de76187b478b3037c8c6c4e97ef4b7f1c03cbc6b0008e04ce7
FROM ${CKAN_BASE_IMAGE}

LABEL org.opencontainers.image.title="rewi/ckan" \
      org.opencontainers.image.description="REWI Unified Wildlife Data Portal: CKAN 2.11.6 with the rewi_* plugins" \
      org.opencontainers.image.vendor="REWI"

USER root

# --- supercronic (ckan-cron) -------------------------------------------------
# A cron made for containers: runs as an unprivileged user, logs to stdout and
# forwards SIGTERM. The binary is verified against the sha256 published with
# the release; Renovate bumps version and digests together.
ARG SUPERCRONIC_VERSION=v0.2.49
ARG SUPERCRONIC_SHA256_AMD64=a53ae236602c7338aba3fbaff40bda6300eae3b9fedb8261eb06cfe3724430c1
ARG SUPERCRONIC_SHA256_ARM64=02aa0cb229ba09050cba6638059dadb9eedc2276632ea43d6a57a2f8c1629dd5
ARG TARGETARCH
RUN set -eu; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in \
        amd64) sha="$SUPERCRONIC_SHA256_AMD64" ;; \
        arm64) sha="$SUPERCRONIC_SHA256_ARM64" ;; \
        *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac; \
    wget -q -O /tmp/supercronic \
        "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-${arch}"; \
    echo "${sha}  /tmp/supercronic" | sha256sum -c -; \
    install -m 0755 /tmp/supercronic /usr/local/bin/supercronic; \
    rm /tmp/supercronic; \
    supercronic -version

# --- Python dependencies -------------------------------------------------------
# Third-party extensions first, without the editable REWI extension, so that
# editing the extension does not invalidate this (slow) layer. CKAN's own
# requirements.txt is the constraints file: an extension that needs a different
# version of a core library fails the build instead of silently replacing it.
# (pip rejects extras in constraints, so they are stripped: the pin is what
# matters.)
# CKAN_CONSTRAINT_OVERRIDES lists the few core pins an extension is allowed to
# raise, each with its reason, so every exception is deliberate and reviewed:
#   requests, urllib3, idna, certifi
#             ckanext-xloader 2.6.0 needs requests>=2.34.2 (CKAN 2.11.6 pins
#             2.33.0), which drags its own dependency floor up. Minor bumps of
#             the HTTP client stack; certifi is a CA bundle and should be new.
#   six, typing-extensions
#             frictionless 5.18.0 / tableschema floors. Pure compatibility
#             shims that are backwards compatible by design.
# Re-check this list (pip install --dry-run --report) on every CKAN bump.
ARG CKAN_CONSTRAINT_OVERRIDES="requests urllib3 idna certifi six typing-extensions typing_extensions"
COPY requirements-ext.txt /srv/app/requirements-ext.txt
RUN set -eu; \
    overrides="$(echo "$CKAN_CONSTRAINT_OVERRIDES" | tr ' ' '|')"; \
    sed -E 's/\[[^]]*\]//' /srv/app/src/ckan/requirements.txt \
        | grep -v -i -E "^(${overrides})==" > /srv/app/ckan-constraints.txt; \
    grep -v '^-e /srv/app/src_extensions/' /srv/app/requirements-ext.txt > /tmp/requirements-thirdparty.txt; \
    pip install --no-cache-dir --src /srv/app/src \
        -c /srv/app/ckan-constraints.txt \
        -r /tmp/requirements-thirdparty.txt; \
    rm /tmp/requirements-thirdparty.txt

# The REWI extension, editable at the path requirements-ext.txt names, so the
# dev compose can bind-mount the working tree over it.
COPY docker-entrypoint.d/lib/check_declarations.py /usr/local/lib/rewi/check_declarations.py
COPY --chown=ckan:ckan-sys extensions/ckanext-rewi_schemas /srv/app/src_extensions/ckanext-rewi_schemas
RUN set -eu; \
    pip install --no-cache-dir --src /srv/app/src \
        -c /srv/app/ckan-constraints.txt \
        -r /srv/app/requirements-ext.txt; \
    pip check; \
    python3 /usr/local/lib/rewi/check_declarations.py; \
    pip freeze --exclude-editable > /srv/app/requirements-ext.lock

# --- Configuration ---------------------------------------------------------------
# All ckan.ini fragments plus licenses.json (referenced by 20-access.ini as
# file:///srv/app/config/licenses.json).
COPY config/ /srv/app/config/
COPY docker-entrypoint.d/10-rewi-config.sh /docker-entrypoint.d/10-rewi-config.sh
COPY docker-entrypoint.d/lib/ /usr/local/lib/rewi/

# ckan_storage is mounted here; a fresh named volume copies this ownership.
# The overlay directory exists so a missing dev mount is not an error, and
# /srv/app/apps is where compose mounts apps/registry.yaml (80-apps.ini).
# rewi-run.sh wraps every non-web CKAN process (compose.yaml); rewi-test.sh
# runs the test suite against *_test databases only (make test, CI).
RUN set -eu; \
    mkdir -p /var/lib/ckan /srv/app/config/ckan.ini.local.d /srv/app/apps /srv/app/cron; \
    chown ckan:ckan-sys /var/lib/ckan; \
    chmod 0755 /docker-entrypoint.d/10-rewi-config.sh \
        /usr/local/lib/rewi/rewi-run.sh /usr/local/lib/rewi/rewi-test.sh; \
    ln -sf /usr/local/lib/rewi/rewi-run.sh /usr/local/bin/rewi-run; \
    ln -sf /usr/local/lib/rewi/rewi-test.sh /usr/local/bin/rewi-test

# Dev image only (ckan-dev): its start script runs `ckan run`, which enables
# the interactive Werkzeug debugger (code execution on an error page) unless
# --disable-debugger is passed, and the dev stack is served through Caddy.
# Pass it; the check fails the build if ckan-dev changes the script's shape.
# (debug = false itself comes from 00-base.ini and 10-rewi-config.sh.)
RUN set -eu; \
    dev=/srv/app/start_ckan_development.sh; \
    if [ -f "$dev" ]; then \
        sed -i 's|^CKAN_OPTIONS=""$|CKAN_OPTIONS="--disable-debugger"|' "$dev"; \
        grep -qx 'CKAN_OPTIONS="--disable-debugger"' "$dev" \
            || { echo "cannot disable the Werkzeug debugger in $dev" >&2; exit 1; }; \
    fi

# ckan-base's prerun.py (and ckan-dev's start script) write CKAN__PLUGINS into
# ckan.ini *before* /docker-entrypoint.d runs, and `ckan db init` in between
# loads whatever is there. Keep it identical to 00-base.ini's plugin line; the
# check below fails the build if the two drift apart.
ENV CKAN__PLUGINS="rewi_theme rewi_access rewi_research rewi_insights rewi_apps rewi_dcat rewi_warehouse rewi_schemas scheming_datasets validation activity comments datastore xloader datatables_view harvest dcat dcat_rdf_harvester dcat_json_harvester structured_data spatial_metadata spatial_query pages tracking image_view text_view" \
    CKAN_STORAGE_PATH=/var/lib/ckan \
    REWI_CRONTAB=/srv/app/cron/crontab

USER ckan

# Bake the merged configuration into ckan.ini so containers that do not run
# start_ckan.sh (workers, cron, harvest) are configured too. Placeholders stay
# as %(CKAN_...)s and resolve from each container's environment at load time.
RUN set -eu; \
    REWI_BUILD_TIME=true bash /docker-entrypoint.d/10-rewi-config.sh; \
    python3 -c 'import configparser, os, sys; \
p = configparser.ConfigParser(interpolation=None); p.optionxform = str; \
p.read(os.environ["CKAN_INI"]); \
ini = p.get("app:main", "ckan.plugins").split(); env = os.environ["CKAN__PLUGINS"].split(); \
sys.exit(0) if ini == env else sys.exit("ckan.plugins in ckan.ini %r != CKAN__PLUGINS %r" % (ini, env))'

# Unchanged from ckan-base: start_ckan.sh (prerun, /docker-entrypoint.d, uwsgi).
# Worker, cron and harvest services override the command in compose.yaml.
