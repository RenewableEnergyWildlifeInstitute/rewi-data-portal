# Makefile -- day-to-day operation of the REWI Unified Wildlife Data Portal.
#
# Every target drives docker compose through deploy/bin/compose.sh, so the
# Makefile, the systemd units and the scripts agree on which compose files
# make up an environment:
#   make up                    production   (deploy/compose.yaml)
#   make up REWI_ENV=staging   + compose.staging.yaml (enables `make seed`)
#   make up REWI_ENV=dev       + compose.dev.yaml (ckan-dev, live extension mount)
# Run `make help` for the list. Maintainer runbooks: docs/maintainer/.

SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

REWI_ENV ?= prod
export REWI_ENV
# Images built here are tagged with the commit they were built from. A
# rollback checks out the old commit and starts its images with --no-build
# (docs/maintainer/apps.md, Rolling back). `REWI_IMAGE_TAG=<old sha> make up`
# is not one: it rebuilds the current checkout under the old tag.
REWI_IMAGE_TAG ?= $(shell git rev-parse --short=12 HEAD 2>/dev/null || echo local)
export REWI_IMAGE_TAG

COMPOSE := deploy/bin/compose.sh
DEV_COMPOSE := REWI_ENV=dev deploy/bin/compose.sh
PYTHON ?= python3

# Docs toolchain (architecture.md 14). docs/requirements.txt, when the docs
# component provides it, wins over the pinned default.
DOCS_VENV := .cache/venv-docs
DOCS_REQUIREMENTS := $(firstword $(wildcard docs/requirements.txt docs/tools/requirements.txt))
MKDOCS_MATERIAL_VERSION := 9.7.7

# Extra arguments for pytest in `make test`, e.g. PYTEST_ARGS='-k access -x'.
PYTEST_ARGS ?=
# Backup run to restore (`make restore RUN=run-20261014T020000Z`).
RUN ?= latest

.PHONY: help
help: ## Show this help
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-18s\033[0m %s\n", $$1, $$2}'
	@echo "  REWI_ENV=$(REWI_ENV)  REWI_IMAGE_TAG=$(REWI_IMAGE_TAG)"

# --- configuration -----------------------------------------------------------

deploy/.env:
	@echo "deploy/.env is missing. Create it with:"
	@echo "    cp deploy/.env.example deploy/.env && make secrets"
	@exit 1

.PHONY: secrets
secrets: ## Fill every CHANGE_ME_* in deploy/.env with a random secret
	deploy/bin/secrets.sh deploy/.env

.PHONY: config
config: deploy/.env ## Validate the compose configuration for REWI_ENV
	$(COMPOSE) --profile batch --profile apps-extra --profile restore config --quiet
	@echo "compose configuration for REWI_ENV=$(REWI_ENV) is valid"

# --- lifecycle -----------------------------------------------------------------

# rewi/r-geo:4.3.3 is the local-only base of every R image (apps/r-geo).
# Compose cannot order builds, and `build --pull` would look for it on a
# registry, so it is built here first with plain docker; the R images are
# then built WITHOUT --pull (their FROM is this local image) and the
# registry-based images (ckan, backup) WITH it.
R_GEO_IMAGE := rewi/r-geo:4.3.3
R_IMAGES := app-solar-sim app-spatcovext r-batch
PULLED_IMAGES := ckan backup

.PHONY: r-geo
r-geo: ## Build the shared R base image rewi/r-geo:4.3.3 (PULL=1 refreshes rocker)
	docker build $(if $(filter 1,$(PULL)),--pull) -t $(R_GEO_IMAGE) apps/r-geo

.PHONY: build
build: deploy/.env ## Build all images (base R image first, then everything else)
	$(MAKE) r-geo PULL=1
	$(COMPOSE) --profile batch build --pull $(PULLED_IMAGES)
	$(COMPOSE) --profile batch --profile apps-extra build $(R_IMAGES)

.PHONY: up
up: deploy/.env ## Build, start every service, wait for healthy, smoke-test
	$(MAKE) r-geo
	$(COMPOSE) up -d --wait db
	deploy/bin/check-db-passwords.sh
	$(COMPOSE) up -d --build --wait --remove-orphans
	deploy/bin/datastore-permissions.sh
	deploy/bin/smoke.sh

.PHONY: down
down: ## Stop and remove the containers (volumes are kept)
	$(COMPOSE) --profile apps-extra down --remove-orphans

.PHONY: logs
logs: ## Follow the logs (SERVICE=ckan for one service)
	$(COMPOSE) logs -f --tail=200 $(SERVICE)

.PHONY: ps
ps: ## Show service status and health
	$(COMPOSE) ps

.PHONY: smoke
smoke: ## Run the post-deploy smoke checks against the running stack
	deploy/bin/smoke.sh

.PHONY: restart-workers
restart-workers: ## Restart workers, cron and harvest consumers (after code changes in dev)
	$(COMPOSE) restart ckan-worker ckan-worker-evidence ckan-cron harvest-gather harvest-fetch

.PHONY: upgrade
upgrade: deploy/.env ## Back up, rebuild with fresh base images, migrate, smoke-test (SKIP_BACKUP=1 to skip)
ifneq ($(SKIP_BACKUP),1)
	$(MAKE) backup
endif
	$(MAKE) r-geo PULL=1
	$(COMPOSE) --profile batch build --pull $(PULLED_IMAGES)
	$(COMPOSE) --profile batch --profile apps-extra build $(R_IMAGES)
	@# The ckan service runs `ckan db upgrade`, `-p rewi_schemas`, `-p rewi_access`,
	@# `ckan rewi-warehouse upgrade` and builds stale insights marts on start
	@# (CKAN_RUN_MIGRATIONS=true).
	$(COMPOSE) up -d --wait db
	deploy/bin/check-db-passwords.sh
	$(COMPOSE) up -d --wait --remove-orphans
	deploy/bin/datastore-permissions.sh
	deploy/bin/smoke.sh

.PHONY: db-bootstrap
db-bootstrap: deploy/.env ## Re-apply deploy/postgres/initdb/*.sql; set every role's password from deploy/.env
	deploy/bin/db-bootstrap.sh

.PHONY: seed
seed: ## Load demo data (`ckan rewi-seed demo`; dev and staging only)
	@if [ "$(REWI_ENV)" = prod ]; then \
	  echo "make seed loads demo data and is disabled for REWI_ENV=prod"; exit 1; fi
	$(COMPOSE) exec -T ckan ckan -c /srv/app/ckan.ini rewi-seed demo

# --- backups ---------------------------------------------------------------------

.PHONY: backup-init
backup-init: deploy/.env ## Initialise the restic repository (once per repository)
	$(COMPOSE) --profile batch run --rm backup /usr/local/bin/backup.sh init

.PHONY: backup
backup: deploy/.env ## Back up databases, files and .env to restic now
	$(COMPOSE) --profile batch run --rm backup

.PHONY: backups
backups: deploy/.env ## List complete backup runs
	$(COMPOSE) --profile restore run --rm restore /usr/local/bin/restore.sh runs

.PHONY: restore
restore: deploy/.env ## DESTRUCTIVE: restore backup RUN (default latest) into this stack
	deploy/bin/restore.sh $(RUN)

.PHONY: restore-test
restore-test: deploy/.env ## Restore the latest backup into a throwaway project and verify it
	deploy/bin/restore-test.sh $(RUN)

# --- tests and docs ----------------------------------------------------------------

.PHONY: test
test: deploy/.env ## Run the CKAN extension tests in ckan-dev against *_test databases
	$(DEV_COMPOSE) build ckan
	$(DEV_COMPOSE) up -d --wait db solr redis
	@# Creates the *_test databases if this dev cluster predates them.
	$(DEV_COMPOSE) exec -T -e REWI_CREATE_TEST_DBS=true db \
	  psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres \
	  -f /docker-entrypoint-initdb.d/40_test_databases.sql
	@# DataStore grants and populate_full_text_trigger() in datastore_test.
	REWI_ENV=dev deploy/bin/datastore-permissions.sh --test
	$(DEV_COMPOSE) run --rm --no-deps ckan rewi-test $(PYTEST_ARGS)

.PHONY: test-infra
test-infra: ## Run the infrastructure tests (compose, scripts, config; no Docker needed)
	$(PYTHON) -m pytest -q -p no:cacheprovider deploy/tests

.PHONY: test-infra-docker
test-infra-docker: ## Infrastructure tests incl. Docker: initdb bootstrap, backup/restore round trip
	REWI_DOCKER_TESTS=1 $(PYTHON) -m pytest -q -p no:cacheprovider deploy/tests

.PHONY: lint
lint: ## Lint shell scripts (shellcheck) and Python (ruff) owned by infra
	uvx --from shellcheck-py shellcheck -x \
	  deploy/bin/*.sh deploy/backup/*.sh deploy/cron/run-job.sh \
	  ckan/docker-entrypoint.d/10-rewi-config.sh ckan/docker-entrypoint.d/lib/*.sh
	uvx ruff check deploy/tests ckan/docker-entrypoint.d/lib

# API tokens of the demo users, written by `make e2e` (mode 600, git-ignored).
E2E_TOKENS := .cache/e2e-tokens.json

.PHONY: e2e-deps
e2e-deps: ## Install the e2e dependencies (pytest, requests, Playwright + Chromium)
	$(PYTHON) -m pip install -r tests/e2e/requirements.txt
	$(PYTHON) -m playwright install --with-deps chromium

.PHONY: e2e
e2e: deploy/.env ## Run tests/e2e against the running stack (after `make up` and `make seed`)
	@# One API token per demo user (`ckan rewi-seed tokens`, needs the seed).
	@mkdir -p "$(dir $(E2E_TOKENS))"
	umask 077; $(COMPOSE) exec -T ckan ckan -c /srv/app/ckan.ini rewi-seed tokens > "$(E2E_TOKENS)"
	@# localhost = Caddy's internal CA, which the test client cannot verify.
	domain="$$(sed -n 's/^PORTAL_DOMAIN=//p' deploy/.env)"; \
	verify=true; [ "$$domain" != localhost ] || verify=false; \
	REWI_E2E_BASE_URL="$${REWI_E2E_BASE_URL:-https://$$domain}" \
	REWI_E2E_VERIFY_TLS="$${REWI_E2E_VERIFY_TLS:-$$verify}" \
	REWI_E2E_TOKENS="$(CURDIR)/$(E2E_TOKENS)" \
	REWI_SEED_PASSWORD="$${REWI_SEED_PASSWORD:-$$(sed -n 's/^REWI_SEED_PASSWORD=//p' deploy/.env)}" \
	  $(PYTHON) -m pytest tests/e2e $(PYTEST_ARGS)

.PHONY: check-generated
check-generated: ## Fail if generated files are stale (Caddy routes, camtrap fixtures, e2e matrix)
	$(PYTHON) apps/tools/gen_caddy.py --check
	$(PYTHON) tests/fixtures/generate_camtrap.py --check
	$(PYTHON) tests/e2e/matrix_rule.py --check

$(DOCS_VENV)/bin/mkdocs:
	$(PYTHON) -m venv $(DOCS_VENV)
	$(DOCS_VENV)/bin/pip install -q --upgrade pip
ifneq ($(DOCS_REQUIREMENTS),)
	$(DOCS_VENV)/bin/pip install -q -r $(DOCS_REQUIREMENTS)
else
	$(DOCS_VENV)/bin/pip install -q mkdocs-material==$(MKDOCS_MATERIAL_VERSION)
endif

.PHONY: docs
docs: $(DOCS_VENV)/bin/mkdocs ## Build the MkDocs site into site/ (served by Caddy at /docs/)
	$(DOCS_VENV)/bin/mkdocs build --strict --site-dir site

# --- host installation --------------------------------------------------------------

.PHONY: install-systemd
install-systemd: ## Install and enable the backup/r-batch timers (sudo; restore drill on staging)
	@for unit in deploy/systemd/*.service deploy/systemd/*.timer; do \
	  sed -e "s#/opt/rewi-data-portal#$(CURDIR)#g" \
	      -e "s#^Environment=REWI_ENV=.*#Environment=REWI_ENV=$(REWI_ENV)#" \
	      "$$unit" | sudo tee "/etc/systemd/system/$$(basename "$$unit")" > /dev/null; \
	done
	sudo systemctl daemon-reload
	sudo systemctl enable --now rewi-backup.timer rewi-covariates-refresh.timer rewi-fit-sim-model.timer
	@if [ "$(REWI_ENV)" = staging ]; then sudo systemctl enable --now rewi-restore-test.timer; fi
	systemctl list-timers 'rewi-*'
