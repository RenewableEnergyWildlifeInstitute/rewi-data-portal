# Documentation

This site is MkDocs with the Material theme (R31, architecture.md 14).
`mkdocs.yml` is at the repository root, and the pages are in `docs/`.

```sh
make docs                          # mkdocs build --strict into site/
.cache/venv-docs/bin/mkdocs serve  # live preview on http://127.0.0.1:8000
```

`make docs` creates `.cache/venv-docs` from `docs/tools/requirements.txt`
(exact pins) the first time. After changing the pins, delete the venv. The
build is **strict**: a broken link, a missing image, a missing snippet or a
page in `nav` that does not exist fails it. CI runs `make docs` on every
push. On the server, Caddy serves `site/` at `/docs/`.

## Figures

Every audience section has figures. There are three kinds, each with one
source:

| Kind | Source | Made by | Used for |
|---|---|---|---|
| Diagrams | `docs/diagrams/*.mmd` (Mermaid) | Rendered in the browser by Material | Component, containers and networks, pipeline, request states, tier decision, backup, harvest, download hook, app auth, package-type registration |
| Screenshots | `docs/assets/screenshots/*.png` | `docs/tools/screenshots.py` (Playwright) against a seeded portal | Search, upload form, reports, dashboards, request queues, the simulator |
| ERD | `docs/assets/erd/*.svg` | `docs/tools/erd.py` (eralchemy2) against `rewi_evidence` | [Warehouse schema](warehouse-schema.md) |

**Diagrams** are pulled into pages with `pymdownx.snippets`, so each one is
written once:

````markdown
```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```
````

The same mechanism includes example files in the
[package-type tutorial](package-types.md#tutorial-adding-bat_acoustic_v1).

### Screenshots

Regenerate them whenever the theme or a captured page changes. You need a
running dev or staging stack with the demo data:

```sh
make up REWI_ENV=dev && make seed REWI_ENV=dev
pip install -r docs/tools/requirements-figures.txt
python -m playwright install chromium
PORTAL_URL=https://localhost REWI_SEED_PASSWORD=... python docs/tools/screenshots.py
python docs/tools/screenshots.py --list          # what is captured
python docs/tools/screenshots.py --only search   # one shot
```

The script logs in as the seeded users (`admin_alpha`, `manager_alpha`,
`viewer_alpha`, `manager_beta`, `outsider`, `sysadmin_rewi`) with
`REWI_SEED_PASSWORD`. It outlines the parts each page describes with a
REWI-orange CSS outline, and writes `docs/assets/screenshots/<name>.png`. A
missing outline target is reported but does not stop the run, because
templates change. Check the list it prints.

If Chromium's system libraries cannot be installed on the host, run the
script in the Playwright image on the host network:

```sh
docker run --rm --network host -v "$PWD:/work" -w /work \
  -e PORTAL_URL=https://localhost -e REWI_SEED_PASSWORD \
  mcr.microsoft.com/playwright/python:v1.48.0-jammy \
  python docs/tools/screenshots.py
```

If an app's proxy route is unusable (for example while the Shiny
websocket does not get through `forward_auth`), capture that app straight
from its container on the compose `web` network. The script then sends the
identity headers that `forward_auth` would add:

```sh
docker run --rm --network rewi_web -v "$PWD:/work" -w /work -e PORTAL_URL=https://localhost \
  mcr.microsoft.com/playwright/python:v1.48.0-jammy \
  python docs/tools/screenshots.py --only simulation \
    --direct-app solar-camtrap-sim=http://app-solar-sim:3838
```

### Warehouse ERD

```sh
REWI_EVIDENCE_URL=postgresql://wh_owner:...@<db-host>/rewi_evidence python docs/tools/erd.py
```

The script writes one SVG per schema to `docs/assets/erd/<schema>.svg`.
Cross-schema links are drawn by hand, as Mermaid, on the
[Warehouse schema](warehouse-schema.md#how-the-schemas-connect) page. It
needs Graphviz
(`apt-get install graphviz libgraphviz-dev`). The `db` container publishes
no port, so run it in a container on the compose `db` network (see the
script's docstring). Regenerate after every Warehouse migration.

## Generated pages

| Page | Generated from | How |
|---|---|---|
| [Built-in package types](package-types/index.md) and one page per type | `ext/package_types/*/` (README, manifest, Table Schemas) | `docs/tools/hooks.py`, at every build |
| The tables in [Configuration reference](../maintainer/config-reference.md) | `ckan/config/ckan.ini.d/*.ini`, `deploy/config/*/90-*.ini` | `docs/tools/hooks.py`, at every build |
| [DCAT crosswalk](dcat-crosswalk.md) | `ext/dcat/crosswalk.yaml` | `ckan rewi-dcat crosswalk-doc docs/developer/dcat-crosswalk.md`. **Do not edit by hand.** CI fails when it is stale. |

`docs/tools/tests/` tests the hooks, and checks that every `rewi.*` setting
the code reads is documented in the configuration reference, and that the
tutorial's package type loads in the real registry.

## Writing style

- Write for the section's reader: users do not need table names, and
  developers do.
- Cite requirement numbers (R1–R32) where a behaviour exists because of
  one, and architecture sections where design detail lives. Do not copy
  long passages.
- Use the UI's own labels, in bold, as they appear on the page.
- Static portal pages (`/pages/about`, `/pages/tiers`) are **not** part of
  this site. They are created by `ckan rewi-theme ensure-pages` from
  `ext/theme/pages/*.md`, and sysadmins edit them in the portal.
