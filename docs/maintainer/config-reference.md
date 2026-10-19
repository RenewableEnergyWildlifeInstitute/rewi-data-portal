# Configuration reference

This page lists every `rewi.*` and `ckan.auth.*` setting. See
[Installation](install.md#how-configuration-works) for how the fragments are
merged into `ckan.ini`, and why settings must never be passed as
environment variables.

- **Where to change a setting:** in its fragment under
  `ckan/config/ckan.ini.d/` (or, for dev and staging only, in
  `deploy/config/<env>/90-*.ini`). Then rebuild and restart.
- **Defaults:** every `rewi.*` key is declared by its plugin
  (`IConfigDeclaration`). A key missing from `ckan.ini` takes the declared
  default, and `ckan config declaration rewi_access` (or another plugin
  name) prints the declarations. A value written `${CKAN_...}` below is a
  `%(CKAN_...)s` placeholder, filled from `deploy/.env` at run time.
- **Values you will most likely change:** `rewi.access.public_license_id`,
  `rewi.access.max_grant_days`, `rewi.insights.min_studies` /
  `min_owners`, `rewi.warehouse.bcr_url` / `bcr_sha256`,
  `rewi.crossref.mailto`, `rewi.theme.typekit_enabled`.

!!! warning "Settings that must change together"
    - `rewi.insights.min_studies` / `rewi.insights.min_owners` and the
      r-batch environment variables `REWI_MIN_STUDIES` / `REWI_MIN_OWNERS`
      (default 5 and 3). Otherwise the simulator releases species that the
      dashboards would hide, or the other way round.
    - `rewi.access.public_license_id` and the seed's `PUBLIC_LICENSE`
      (`ckanext/rewi_schemas/seed/plan.py`), in dev and staging.
    - `scheming.dataset_schemas` in `10-packages.ini` and `30-research.ini`:
      the later one wins.

## Settings as deployed

These tables are generated from the fragments each time the site is built,
so they always show the values actually in the repository.

<!-- rewi:config-from-fragments -->

## Declared settings not set in any fragment

These keep their declared defaults unless you add them to a fragment.

| Key | Default | Notes |
|---|---|---|
| `rewi.warehouse.archive_path` | *(empty)* = `<ckan.storage_path>/evidence_archive` | Root of the Warehouse input archive |
| `rewi.warehouse.boundaries_path` | *(empty)* = `<ckan.storage_path>/evidence_boundaries` | Where `load-boundaries` caches downloaded boundary files |
| `rewi.warehouse.download_max_bytes` | `1073741824` | Largest input a load archives (linked resources are downloaded) |
| `rewi.seed.password_env` | `REWI_SEED_PASSWORD` | Environment variable holding the demo users' password; `<NAME>_<USER>` overrides it per user |

`rewi.seed.enabled` (default `false`) is set to `true` only by the dev and
staging overlays. It is listed with them above. Never set it in production.

## CKAN core settings the portal depends on

These are not `rewi.*` or `ckan.auth.*`, but changing them breaks a
guarantee:

| Key | Value | Breaks if changed |
|---|---|---|
| `ckan.plugins` | see `00-base.ini` | Plugin order: `rewi_theme` first, `rewi_schemas` before `validation` |
| `ckanext.validation.run_on_create_async` / `run_on_update_async` | `true` | Sync and async validation selection (there are no `run_on_*_sync` keys) |
| `ckan.datastore.sqlsearch.enabled` | `false` | E6: free SQL would bypass the tier checks |
| `ckan.csrf_protection.ignore_extensions` | `false` | E12: CSRF on REWI forms |
| `ckan.views.default_views` | `datatables_view` | E8: previews are gated per file |
| `licenses_group_url` | `file:///srv/app/config/licenses.json` | The `rewi-restricted-grant` licence |
| `ckanext.dcat.rdf.profiles` | `dcat_us_3 rewi_dcat` | E15: restricted DCAT distributions |
| `ckan.max_resource_size` | `1024` | Upload limit in MB; Caddy allows 1100 MB request bodies |
