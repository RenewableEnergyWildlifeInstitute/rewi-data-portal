# Repository map

This page shows where everything lives, and which build-plan component
owns it. `ext/` abbreviates
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/`.

```text
rewi-data-portal/
├── Makefile                      every operation: up, test, e2e, docs, backup, ...
├── mkdocs.yml                    this site
├── renovate.json                 image digest and git SHA pins
├── .github/workflows/ci.yml      python, r, docs, images; nightly e2e
├── deploy/                       Docker Compose deployment (component infra)
│   ├── compose.yaml              production services, networks, volumes
│   ├── compose.dev.yaml          ckan-dev, live extension mount, test databases
│   ├── compose.staging.yaml      staging overlay (enables the seed)
│   ├── .env.example              every variable, documented
│   ├── bin/                      compose.sh, init-env.sh, smoke.sh, restore*.sh, add-analyst.sh, ...
│   ├── caddy/Caddyfile           TLS, header stripping, /docs/, apps import, CKAN
│   ├── config/{dev,staging}/     90-*.ini overlays
│   ├── cron/crontab              ckan-cron schedule (supercronic)
│   ├── postgres/initdb/          databases and roles (10_ckan, 20_datastore, 30_evidence, 40_test)
│   ├── backup/                   rewi/backup image: backup.sh, restore.sh
│   ├── systemd/                  host timers: backup, r-batch jobs, restore drill
│   └── tests/                    infrastructure tests (no Docker needed by default)
├── ckan/
│   ├── Dockerfile                rewi/ckan FROM ckan/ckan-base:2.11.6-py3.10
│   ├── requirements-ext.txt      pinned CKAN extensions
│   ├── config/
│   │   ├── ckan.ini.d/NN-*.ini   configuration fragments, one per component
│   │   └── licenses.json         CKAN licences + rewi-restricted-grant
│   ├── docker-entrypoint.d/      10-rewi-config.sh: fragments, migrations, pages, marts
│   ├── tools/                    vendor_rewi_standards.py: copy a pinned commit of the REWI portal standards
│   └── extensions/ckanext-rewi_schemas/
│       ├── setup.py              entry points of all nine plugins + the DCAT profile
│       └── ckanext/rewi_schemas/ (ext/)
│           ├── plugin.py         rewi_schemas: package types, validation modes, forms
│           ├── registry.py       package-type registry (no CKAN import)
│           ├── interfaces.py     IRewiPackageType, IRewiPackageValidation
│           ├── package_types/    built-in types + manifest.schema.json
│           ├── packages/         package validation job, fingerprint, import, /package-types
│           ├── schemas/          scheming: rewi_dataset/project/paper.json, presets
│           ├── validation_templates/  original starter Table Schemas (legacy_table_v1)
│           ├── access/           rewi_access: tiers, download gate, requests, grants, audit
│           ├── research/         rewi_research: projects, papers, /search, Crossref
│           ├── warehouse/        rewi_warehouse: alembic/ (rewi_evidence DDL), loader, mappings/, dossier
│           ├── dcat/             rewi_dcat: profile, harvest hooks, crosswalk.yaml
│           ├── insights/         rewi_insights: marts SQL, dashboards, coverage map
│           ├── apps/             rewi_apps: /apps gallery, forward_auth endpoint, IRewiInsight
│           ├── theme/            rewi_theme: templates, tokens, fonts, static pages
│           ├── seed/             rewi_seed: demo data (dev and staging only)
│           ├── migration/        CKAN-db alembic: rewi_schemas/, rewi_access/
│           └── tests/<component>/  pytest-ckan tests
├── apps/                         R and Shiny (components apps-platform, simapp)
│   ├── registry.yaml             container-app registry
│   ├── tools/gen_caddy.py        registry -> apps/generated/apps.caddy
│   ├── generated/apps.caddy      committed; CI checks it is fresh
│   ├── _template/                starter Shiny app
│   ├── r-geo/                    rewi/r-geo:4.3.3 base image
│   ├── spatcovext/               R package rewicov + the covariate Shiny app
│   ├── solar-camtrap-sim/        the R25 simulator
│   └── jobs/                     r-batch: covariates_refresh.R, fit_sim_model.R
├── tests/
│   ├── e2e/                      tier matrix and flows against a running stack
│   └── fixtures/                 synthetic Camtrap DP generator
└── docs/
    ├── requirements.md, architecture.md, build-plan.json   design documents, not edited here
    ├── index.md, user/, admin/, maintainer/, developer/      pages
    ├── diagrams/*.mmd            Mermaid sources
    ├── assets/                   rewi.css, screenshots/, erd/
    └── tools/                    hooks.py, screenshots.py, erd.py, requirements*.txt, tests/
```

## Component ownership

The build plan, `docs/build-plan.json`, splits the code into components.
Each one owns its paths and its configuration fragment, if it has one.

| Component | Main paths | Fragment |
|---|---|---|
| infra | `deploy/`, `ckan/Dockerfile`, `Makefile`, CI | `00-base.ini` |
| packages | `ext/plugin.py`, `ext/registry.py`, `ext/package_types/`, `ext/packages/` | `10-packages.ini` |
| access | `ext/access/` | `20-access.ini` |
| research | `ext/research/` | `30-research.ini` |
| warehouse | `ext/warehouse/` | `40-warehouse.ini` |
| dcat | `ext/dcat/` | `50-dcat.ini` |
| theme | `ext/theme/` | `60-theme.ini` |
| insights | `ext/insights/` | `70-insights.ini` |
| apps-platform | `ext/apps/`, `apps/registry.yaml`, `apps/tools/`, `apps/_template/` | `80-apps.ini` |
| simapp | `apps/spatcovext/`, `apps/solar-camtrap-sim/`, `apps/jobs/`, `apps/r-geo/` | None |
| testing | `ext/seed/`, `tests/` | None |
| docs | `mkdocs.yml`, `docs/` except the design documents | None |
