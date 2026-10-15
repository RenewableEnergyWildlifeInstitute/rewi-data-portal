#!/bin/bash
# secrets.sh [ENV_FILE]: replace every CHANGE_ME_* placeholder in deploy/.env
# with a fresh random secret (48 hex characters). `make secrets` runs it.
#
# Hex because the values end up inside postgresql:// URLs and ckan.ini
# interpolation, where '%', '@', '/' and ':' would need escaping. Values that
# were already changed are left alone, so it is safe to run again after
# adding a new variable from .env.example.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

env_file="${1:-$REWI_DEPLOY_DIR/.env}"
[ -f "$env_file" ] || rewi_die "$env_file not found (cp deploy/.env.example deploy/.env first)"

tmp="$(mktemp "${env_file}.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
replaced=0
while IFS= read -r line || [ -n "$line" ]; do
    if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=CHANGE_ME_[A-Za-z0-9_]*$ ]]; then
        printf '%s=%s\n' "${BASH_REMATCH[1]}" "$(openssl rand -hex 24)"
        replaced=$((replaced + 1))
    else
        printf '%s\n' "$line"
    fi
done < "$env_file" > "$tmp"
chmod 600 "$tmp"
mv "$tmp" "$env_file"
trap - EXIT
rewi_log "generated $replaced secret(s) in $env_file"
