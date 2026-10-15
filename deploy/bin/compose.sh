#!/bin/bash
# compose.sh [COMPOSE ARGS...]: `docker compose` with this deployment's files.
#
#     deploy/bin/compose.sh ps
#     REWI_ENV=dev deploy/bin/compose.sh logs -f ckan
#
# See lib.sh for how REWI_ENV selects the overlay.
set -euo pipefail
# shellcheck source=deploy/bin/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
rewi_compose "$@"
