# Verification log

The architecture marks some assumptions for verification: things that had
to be confirmed in a test container before anyone relied on them. Risk 11 in
the architecture's
[risks and open questions](../architecture.md#15-risks-and-open-questions)
covers them. This page records each check: what was checked, its outcome
and its source. It also records later checks, such as upgrade spikes,
restore drills and assumptions that an incident disproved.

## Statuses

Each check has one of these statuses:

| Status | Meaning |
|---|---|
| verified | Confirmed as designed |
| verified, differs | It works, but not as first assumed. The notes say how. |
| open | Not yet checked |
| failed | The fallback applies |

## Adding an entry

Append a row by pull request. Give the date, the component, what was
checked and how, and the outcome. The component is the build-plan id, or
`ops` for operations. Do not edit old rows. If something changes, add a
new row that supersedes the old one, and say so in it.

## Architecture assumptions

| Item | Status | Date | Component | Result and source |
|---|---|---|---|---|
| CKAN 2.11 on PostgreSQL 17 (`postgis/postgis:17-3.5`) | verified (partly) | 2026-10 | infra | (infra spike) (1) CKAN 2.11.6 on postgis/postgis:17-3.5 (PostgreSQL 17.5, PostGIS 3.5): db init and plugin migrations OK (alembic 4a5e3465beb6), status_show healthy, backup/restore drill passed; CKAN's own full test suite on PG17 not yet run, so the PG16 fallback stays documented. |
| Caddy patch tag | verified | 2026-10 | infra | (2) caddy:2.10-alpine = v2.10.2 (sha256:4c6e91c6ed0e...). |
| supercronic version | verified | 2026-10 | infra | (3) supercronic v0.2.49, binary pinned by sha256 for amd64 and arm64 in ckan/Dockerfile. |
| restic apk version | verified | 2026-10 | infra | (4) restic 0.18.1 from Alpine community in rewi/backup (postgres:17-alpine). |
| Solr version in `ckan/ckan-solr:2.11-solr9-spatial` | verified | 2026-10 | infra | (5) ckan/ckan-solr:2.11-solr9-spatial = Solr 9.9.0. |
| RQ workers on WSL2 | observed | 2026-10 | infra | Note: on a WSL2 host idle RQ workers exit after about 6.5 min (redis-py socket TimeoutError) and compose restarts them. |
| DCAT-US access-level property in ckanext-dcat 2.4.4 `dcat_us_3` | verified, differs | 2026-10-15 | dcat | DCAT-US access level in ckanext-dcat 2.4.4 dcat_us_3 - VERIFIED 2026-10-15 by component dcat: the profile exposes no DCAT-US access-level property (no pod:accessLevel or dcat-us:accessRestriction; the DCATUS namespace is used only for geographicBoundingBox, describedBy, liabilityStatement and purpose). Access is published only as dct:accessRights, with the EU access-right URIs Public / RESTRICTED from rewi_dcat. Source: ckanext/dcat/profiles/dcat_us_3.py and base.py in ckanext-dcat 2.4.4. |
| ckanext-dcat 2.4.4 catalog paging URIs | verified, differs | 2026-10 | dcat | ckanext-dcat 2.4.4 puts q/fq into catalog paging URIs unencoded; rewi_dcat wraps ckanext.dcat.logic._pagination_info (dcat/paging.py) - re-check on every ckanext-dcat bump. |
| `IXloader.can_upload` exists in xloader 2.6.0 | verified | 2026-10-14 | packages | Confirmed in the architecture review (architecture.md 4.6). It is the [R10](../requirements.md#r10 "Unvalidated data stay as files") guard that keeps unvalidated files out of the DataStore. |
| `IMiddleware.make_middleware` runs after `register_package_blueprints` | verified | 2026-10-14 | access | Confirmed in the architecture review (architecture.md 6.4, E2). The download middleware can therefore wrap the `project` and `paper` resource-download endpoints too. |
| CKAN 2.12 scheduler and `--no-scheduler` | open | | infra | Taken from the 2.12 changelog. Check on the 2.12 branch ([upgrade checklist](upgrades.md#upgrading-to-ckan-212), step 5). |
| CKAN 2.12 file storages with S3 presigned URLs | open | | infra | Optional for 2.12. Downloads must still pass the E2 middleware. |
| CKAN's own test suite on PostgreSQL 17 | open | | infra | Not yet run. Until it passes, `postgis/postgis:16-3.5` stays the documented fallback (architecture.md 1.2). |

## Operational checks

| Date | Component | Check | Result |
|---|---|---|---|
| 2026-10-19 | testing | Full integration run on the dev stack (round 3): `make up`, `make test`, `make seed`, `make e2e`, `make test-infra`, `make check-generated`, `make docs`, `make lint`, `make config` for dev/staging/prod, warehouse and CKAN migrations, rewicov and solar-camtrap-sim testthat/shinytest2 image builds | Passed: 1775 checks, 0 failures. CKAN extension pytest 1171 passed (9 skipped); e2e 68 passed (4 skipped); deploy/tests 157 passed (9 skipped, Docker-only tests off without `REWI_DOCKER_TESTS`); rewicov 243 expectations; solar-camtrap-sim 94 expectations including 6 shinytest2 browser tests. Warehouse at head `wh0002_reference_data`. |
| 2026-10-19 | testing | Download gate: 4 resources (public, meta_only, private dataset, private project) x 5 seeded users, compared with `tests/e2e/expected_matrix.yaml` | Every code matched. Anonymous: 302 to `/user/login?came_from=`. Public: 200 for every logged-in user. Restricted Access: 200 for the granted outsider and org members, 403 for an expired grant. Private: 200 for org members, 403 for everyone else. |
| 2026-10-19 | testing | Accessibility e2e tests | **open**: the 4 a11y tests skipped because the host's Chromium lacks `libasound2t64` (needs `playwright install-deps` on the test host). |
| | ops | Quarterly restore drill (`make restore-test`) | Record each run here. |
