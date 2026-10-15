#!/bin/bash
# init-env.sh PORTAL_DOMAIN [ACME_EMAIL]: create deploy/.env from .env.example
# with fresh secrets. Refuses to overwrite an existing deploy/.env.
#
#     deploy/bin/init-env.sh data.rewi.org ops@rewi.org      # a new server
#     deploy/bin/init-env.sh localhost                        # dev / CI
#
# Backup credentials (RESTIC_REPOSITORY, AWS_*), SMTP and the healthchecks
# URLs still have to be filled in by hand afterwards.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[ "$#" -ge 1 ] || rewi_die "usage: init-env.sh PORTAL_DOMAIN [ACME_EMAIL]"
domain="$1"
email="${2:-webmaster@$domain}"
[[ "$domain" =~ ^[A-Za-z0-9.-]+$ ]] || rewi_die "PORTAL_DOMAIN must be a bare host name"
[[ "$email" =~ ^[^[:space:]@]+@[^[:space:]@]+$ ]] || rewi_die "ACME_EMAIL is not an e-mail address"

env_file="$REWI_DEPLOY_DIR/.env"
[ ! -e "$env_file" ] || rewi_die "$env_file already exists; edit it instead"

umask 077
sed -e "s/^PORTAL_DOMAIN=.*/PORTAL_DOMAIN=$domain/" \
    -e "s/^ACME_EMAIL=.*/ACME_EMAIL=$email/" \
    -e "s/^CKAN_SYSADMIN_EMAIL=.*/CKAN_SYSADMIN_EMAIL=$email/" \
    "$REWI_DEPLOY_DIR/.env.example" > "$env_file"
"$REWI_DEPLOY_DIR/bin/secrets.sh" "$env_file"
rewi_log "wrote $env_file for $domain"
