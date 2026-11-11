# Configuration reference

This page lists every `rewi.*` and `ckan.auth.*` setting, and the CKAN core
settings that the portal depends on.
[Configuration files](install.md#configuration-files) explains how the
fragments are merged into `ckan.ini`, and why a setting must never be
passed as an environment variable.
[Changing a setting](install.md#changing-a-setting) gives the procedure.

## Defaults and placeholders

Each setting is in its fragment under `ckan/config/ckan.ini.d/`. In dev
and staging only, `deploy/config/<env>/90-*.ini` can override it.

Every `rewi.*` key is declared by its plugin through `IConfigDeclaration`.
A key that is missing from `ckan.ini` takes its declared default. To print
a plugin's declarations, run `ckan config declaration <plugin>` in the
`ckan` container, for example `ckan config declaration rewi_access`.

A value written as `${CKAN_...}` in the tables below is a `%(CKAN_...)s`
placeholder. CKAN fills it from `deploy/.env` at run time.

## Settings most likely to change

These are the settings a deployment is most likely to change:

- `rewi.access.public_license_id`
- `rewi.access.max_grant_days`
- `rewi.insights.min_studies` and `rewi.insights.min_owners`
- `rewi.warehouse.bcr_url` and `rewi.warehouse.bcr_sha256`
- `rewi.crossref.mailto`
- `rewi.theme.typekit_enabled`
- `rewi.theme.synthesis_topics` ([Portal pages and Synthesis](synthesis.md#synthesis))

## Settings that must change together

Some settings must match a value elsewhere. Change both in the same pull
request:

| Setting | Must match | If they differ |
|---|---|---|
| `rewi.insights.min_studies` and `rewi.insights.min_owners`, 5 and 3 by default | `REWI_MIN_STUDIES` and `REWI_MIN_OWNERS` in the `r-batch` service of `deploy/compose.yaml` | The simulator releases species that the dashboards hide, or the other way round. See [Changing the 5/3 rule](insights.md#changing-the-53-rule). |
| `rewi.access.public_license_id` | `PUBLIC_LICENSE` in `ckanext/rewi_schemas/seed/plan.py`, which dev and staging use | `make seed` fails, because the portal refuses the licence of the demo PUBLIC datasets |
| `scheming.dataset_schemas` in `10-packages.ini` | `scheming.dataset_schemas` in `30-research.ini` | The later fragment wins, so a schema added only to `10-packages.ini` has no effect |

## Settings as deployed

The docs build generates these tables from the fragments, so they always
show the values in the repository.

<!-- rewi:config-from-fragments -->

## Declared settings not set in any fragment

These settings keep their declared defaults unless you add them to a
fragment:

| Key | Default | Notes |
|---|---|---|
| `rewi.warehouse.archive_path` | Empty, meaning `<ckan.storage_path>/evidence_archive` | The root of the Warehouse input archive |
| `rewi.warehouse.boundaries_path` | Empty, meaning `<ckan.storage_path>/evidence_boundaries` | Where `load-boundaries` caches the boundary files it downloads |
| `rewi.warehouse.download_max_bytes` | `1073741824` | The largest input a load archives. Linked resources are downloaded. |
| `rewi.seed.password_env` | `REWI_SEED_PASSWORD` | The environment variable that holds the demo users' password. `REWI_SEED_PASSWORD_<USER>` overrides it for one user. |

The dev and staging overlays set `rewi.seed.enabled` to `true`, and the
tables above list it with them. Its default is `false`. Never set it in
production.

## CKAN core settings the portal depends on

These settings are not `rewi.*` or `ckan.auth.*` settings, but changing
one breaks a guarantee:

| Key | Value | Breaks if changed |
|---|---|---|
| `ckan.plugins` | See `00-base.ini` | The plugin order: `rewi_theme` first, and `rewi_schemas` before `validation` |
| `ckanext.validation.run_on_create_async`, `run_on_update_async` | `true` | The choice between synchronous and asynchronous validation. There are no `run_on_*_sync` keys. |
| `ckan.datastore.sqlsearch.enabled` | `false` | E6: free SQL would bypass the tier checks |
| `ckan.csrf_protection.ignore_extensions` | `false` | E12: CSRF protection on REWI forms |
| `ckan.views.default_views` | `datatables_view` | E8: previews are gated per file |
| `licenses_group_url` | `file:///srv/app/config/licenses.json` | The `rewi-restricted-grant` licence |
| `ckanext.dcat.rdf.profiles` | `dcat_us_3 rewi_dcat` | E15: restricted DCAT distributions |
| `ckan.max_resource_size` | `1024` | The upload limit in MB. Caddy allows request bodies up to 1100 MB. |
