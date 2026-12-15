# Testing

The portal's tests range from unit tests that need only Python to
end-to-end tests against a running stack with demo data.

| Suite | Where | Runs with | Needs |
|---|---|---|---|
| CKAN extension tests (pytest-ckan) | `ext/tests/<component>/`, `ext/seed/tests/` | `make test` | Docker, for the dev stack's `db`, `solr` and `redis` |
| Infrastructure tests | `deploy/tests/` | `make test-infra`, or `make test-infra-docker` for the initdb and backup round trips | Python, and Docker for the second |
| R tests | `apps/spatcovext/tests/testthat`, `apps/solar-camtrap-sim/tests` | `testthat` locally. CI's `r` job runs only `apps/spatcovext`. | R 4.3.3 or `rewi/r-geo` |
| End-to-end tests | `tests/e2e/` | `make e2e` | A running stack with `make seed` |
| Generated files are fresh | `apps/generated/apps.caddy`, Camtrap fixtures, e2e matrix, DCAT crosswalk | `make check-generated`. CI also checks the crosswalk. | Python |
| Docs | `docs/`, `mkdocs.yml` | `make docs` | Python |
| Docs tooling | `docs/tools/tests/` | `python3 -m pytest docs/tools/tests`. CI does not run these tests. | Python with pytest, PyYAML and jsonschema |

## CKAN extension tests

```sh
make test                              # everything under ext/tests and ext/seed/tests
make test PYTEST_ARGS='-k access -x'   # a subset
```

`make test` builds the dev image, starts `db`, `solr` and `redis`, and
creates the `*_test` databases if needed. It applies the DataStore
permissions to `datastore_test` with
`deploy/bin/datastore-permissions.sh --test`, and runs `rewi-test` inside
a `ckan` dev container. The test configuration uses
`CKAN_TEST_SITE_URL=http://test.ckan.net`, so that URL assertions and the
non-secure session cookie match what the test client sends.

Tests live in `ext/tests/<component>/`, one directory per build-plan
component: `access`, `apps`, `dcat`, `infra`, `insights`, `packages`,
`research`, `theme` and `warehouse`. Logic that needs no database is kept
in modules that do not import CKAN, such as `registry.py`, `apps/auth.py`
and `insights/marts.py`, so most rules are unit-tested without one.

## End-to-end tests and demo data

```sh
make up REWI_ENV=dev           # or staging
make seed REWI_ENV=dev         # ckan rewi-seed demo
make e2e-deps                  # pytest, requests, Playwright + Chromium (once)
make e2e
```

`make e2e` issues one API token per demo user with `ckan rewi-seed tokens`,
written to `.cache/e2e-tokens.json` with mode 600. It then runs
`tests/e2e` against `https://$PORTAL_DOMAIN`. For `localhost`, it sets
`REWI_E2E_VERIFY_TLS=false`, because Caddy's internal CA cannot be
verified.

The tier matrix, `test_tier_matrix.py`, checks every user, tier and
channel against `expected_matrix.yaml`. The channels are download,
redirect, DataStore, dump, previews, validation reports and DCAT.
`matrix_rule.py` generates `expected_matrix.yaml` from the rule and the
seed, and `matrix_rule.py --check` fails when it is stale. Other tests
cover membership, the validation flow, unvalidated data, the upload
policy, app auth, insights, accessibility, and the absence of Trapper
([R32](../requirements.md#r32 "Frictionless data packages, not Trapper")).

CI runs the suite nightly, on `v*` tags before a release is published, and
on manual dispatch. The tier matrix must pass before any release, as the
architecture's [Risks and open questions](../architecture.md#15-risks-and-open-questions)
section requires.

### Demo data

`ckan rewi-seed demo` creates the demo world described in
`ext/seed/plan.py`. It creates only what is missing: a record that already
exists keeps its description and settings when `plan.py` changes them, so
run `ckan rewi-seed demo --reset` (which purges the seeded records first)
to pick up such changes. Every relation a user can have to the data is
represented:

| User | Relation |
|---|---|
| `sysadmin_rewi` | Sysadmin |
| `admin_alpha`, `manager_alpha`, `viewer_alpha` | Administrator, Data Manager and Viewer of Alpha Energy |
| `admin_beta`, `manager_beta` | Administrator and Data Manager of Beta Wildlife |
| `outsider` | No organization |

Alpha Energy owns the Camtrap DP example once per tier:
`demo-camtrap-public`, `demo-camtrap-meta-only` and `demo-camtrap-private`.
`outsider` holds an active grant on the Restricted Access one, `manager_beta` an
expired one, and `admin_beta` a pending request. There are also projects,
papers, every shipped package type, an unvalidated dataset, a harvested
record, and synthetic camera-trap studies across six states, laid out so
that the 5/3 rule releases some states and hides others.

The project `demo-project-example-datasets` holds nine example datasets that
show what validation accepts and what it reports:

| Dataset | Type | Outcome |
|---|---|---|
| `demo-camtrap-nv-kit-fox`, `demo-camtrap-ut-pronghorn` | Camtrap DP 1.0.2 | Pass |
| `demo-camtrap-invalid-values` | Camtrap DP 1.0.2 | Fails on single values: latitude 133, observationType `mammal`, count 0, a timestamp without a UTC offset |
| `demo-camtrap-invalid-links` | Camtrap DP 1.0.2 | Every file passes alone; the package check reports media and observations of a deleted deployment and an unknown media ID |
| `demo-solar-mn-pollinators`, `demo-solar-ca-lizards`, `demo-solar-il-grassland-birds` | REWI Observational 1.0.0 | Pass |
| `demo-solar-invalid-values` | REWI Observational 1.0.0 | Fails on values not in their lists, a `;` list with a space, proportionSearched 1.5 and an unknown unit |
| `demo-solar-invalid-links` | REWI Observational 1.0.0 | Fails on a survey at an unknown location, a species missing from taxa, a group row for an unknown location and a missing required observer |

The CSV files in `ext/seed/data/examples/` are written by
`tests/fixtures/generate_examples.py`, and `--check` reports stale files.
`ext/seed/tests/test_examples.py` runs each example through the portal's
package validation and checks the planned outcome and, for the broken ones,
the reasons. A small file that fails validation is refused at upload, so the
seed stores the broken examples the way a data-package import does: they are
validated in the background and kept with their errors.

The seed needs two switches, so loading the plugin alone can never write
demo data:

- The `rewi_seed` plugin is in `ckan.plugins`.
- `rewi.seed.enabled` is `true`.

Only `deploy/config/{dev,staging}/90-*.ini` set both, and `make seed`
refuses to run with `REWI_ENV=prod`. Demo users get the password
`REWI_SEED_PASSWORD` from `deploy/.env`, which only the dev and staging
compose files pass on. `REWI_SEED_PASSWORD_<USER>` overrides it for one
user. If it is unset, each user gets a random password, printed once.

## Adding a test for a new download channel

When you add a route that returns data or file locations:

1. Gate it with `rewi_resource_download`, which applies the rule in
   `access/policy.py`.
2. Add it to `ext/tests/access/test_matrix.py`.
3. Add it to `tests/e2e/matrix_rule.py`, and regenerate
   `expected_matrix.yaml` with `python3 tests/e2e/matrix_rule.py`.
4. Test it in `tests/e2e/test_tier_matrix.py`.
5. Add it to the channels on this page, and as an enforcement point to
   [Plugins and hooks](plugins-and-hooks.md#enforcement-points).
