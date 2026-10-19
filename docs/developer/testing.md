# Testing

| Suite | Where | Runs with | Needs |
|---|---|---|---|
| CKAN extension tests (pytest-ckan) | `ext/tests/<component>/`, `ext/seed/tests/` | `make test` | Docker (dev stack: db, solr, redis) |
| Infrastructure tests | `deploy/tests/` | `make test-infra` (or `make test-infra-docker` for the initdb and backup round trips) | Python; Docker for the second |
| R tests | `apps/spatcovext/tests/testthat`, `apps/solar-camtrap-sim/tests` | CI `r` job, or `testthat` locally | R 4.3.3 / `rewi/r-geo` |
| End-to-end | `tests/e2e/` | `make e2e` | A running stack with `make seed` |
| Generated files are fresh | `apps/generated/apps.caddy`, camtrap fixtures, e2e matrix, DCAT crosswalk | `make check-generated`; CI | Python |
| Docs | `docs/`, `mkdocs.yml`, `docs/tools/tests/` | `make docs`; `python3 -m pytest docs/tools/tests` | Python |

## CKAN extension tests

```sh
make test                              # everything under ext/tests and ext/seed/tests
make test PYTEST_ARGS='-k access -x'   # a subset
```

`make test` builds the dev image, starts `db`, `solr` and `redis`,
creates the `*_test` databases if needed, applies the DataStore permissions
to `datastore_test` (`deploy/bin/datastore-permissions.sh --test`), and runs
`rewi-test` inside a `ckan` dev container. The test configuration uses
`CKAN_TEST_SITE_URL=http://test.ckan.net`, so URL assertions and the
non-secure session cookie match what the test client sends.

Tests live in `ext/tests/<component>/`, one directory per build-plan
component (`access`, `apps`, `dcat`, `insights`, `packages`, `research`,
`theme`, `warehouse`). Pure-Python logic is kept in modules with no CKAN
import (for example `access/policy.py`, `registry.py`, `insights/marts.py`
rendering) so that most rules are unit-tested without a database.

## End-to-end tests and demo data

```sh
make up REWI_ENV=dev           # or staging
make seed REWI_ENV=dev         # ckan rewi-seed demo
make e2e-deps                  # pytest, requests, Playwright + Chromium (once)
make e2e
```

**The seed** (`ckan rewi-seed demo`) creates the demo world described in
`ext/seed/plan.py`. Each organization has a role, and every relation a user
can have to the data is represented:

| User | Relation |
|---|---|
| `sysadmin_rewi` | Sysadmin |
| `admin_alpha`, `manager_alpha`, `viewer_alpha` | Administrator, Data Manager, Viewer of Alpha Energy |
| `admin_beta`, `manager_beta` | Administrator, Data Manager of Beta Wildlife |
| `outsider` | No organization |

Alpha Energy owns the Camtrap DP example once per tier
(`demo-camtrap-public`, `demo-camtrap-meta-only`, `demo-camtrap-private`).
`outsider` holds an active grant on the META-ONLY one, `manager_beta` an
expired one, and `admin_beta` a pending request. There are also projects,
papers, every shipped package type, an unvalidated dataset, a harvested
record and synthetic camera-trap studies across six states, laid out so
that the 5/3 rule releases some states and hides others.

The seed needs **two switches**, so loading the plugin alone can never
write demo data:

1. the `rewi_seed` plugin, and
2. `rewi.seed.enabled = true`.

Both are set only by `deploy/config/{dev,staging}/90-*.ini`. `make seed`
refuses to run with `REWI_ENV=prod`. Demo users get the password
`REWI_SEED_PASSWORD` from `deploy/.env` (dev and staging compose only;
`REWI_SEED_PASSWORD_<USER>` overrides one user). If it is unset, each user
gets a random password, printed once.

**`make e2e`** issues one API token per demo user (`ckan rewi-seed tokens`,
written to `.cache/e2e-tokens.json` with mode 600), then runs `tests/e2e`
against `https://$PORTAL_DOMAIN`. For `localhost`, Caddy's internal CA
cannot be verified, so `REWI_E2E_VERIFY_TLS=false` is set automatically.

The suite covers:

- the **tier matrix** (`test_tier_matrix.py`): every user × tier × channel
  (download, redirect, DataStore, dump, previews, validation reports,
  DCAT), against `expected_matrix.yaml`. `matrix_rule.py --check` keeps
  that file consistent with the rule and the seed;
- membership, the validation flow (sync, async, promotion), unvalidated
  data, the upload policy, app auth, insights, accessibility, and the
  absence of Trapper (R32).

CI runs the e2e suite nightly, on `v*` tags (before a release is published)
and on manual dispatch. The tier matrix must pass before any release
(architecture.md 15, risk 2).

## Adding a test for a new download channel

If you add any route that returns data, add it to:

1. `access/policy.py`'s callers, so it is gated by `rewi_resource_download`;
2. `tests/e2e/test_tier_matrix.py` and `expected_matrix.yaml`, as a new
   channel;
3. this page and [Plugins and hooks](plugins-and-hooks.md), as an
   enforcement point.
