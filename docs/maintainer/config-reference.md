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

- `rewi.access.public_license_id` and `rewi.access.public_license_ids`,
  both `cc-by-sa` (CC BY-SA 4.0, client decision 2026-12-11). A Public save
  naming another licence than these (other than a tier licence, which is
  replaced) is refused.
- `rewi.access.meta_only_license_id` (`rewi-restricted-grant`) and
  `rewi.access.private_license_id` (`rewi-hidden`), the licences that
  Restricted Access and Private datasets get on every save
- `rewi.access.max_grant_days`
- `rewi.insights.min_studies` and `rewi.insights.min_owners`
- `rewi.warehouse.bcr_url` and `rewi.warehouse.bcr_sha256`
- `rewi.crossref.mailto`
- `rewi.theme.typekit_enabled`

## Settings that must change together

Some settings must match a value elsewhere. Change both in the same pull
request:

| Setting | Must match | If they differ |
|---|---|---|
| `rewi.insights.min_studies` and `rewi.insights.min_owners`, 5 and 3 by default | `REWI_MIN_STUDIES` and `REWI_MIN_OWNERS` in the `r-batch` service of `deploy/compose.yaml` | The simulator releases species that the dashboards hide, or the other way round. See [Changing the 5/3 rule](insights.md#changing-the-53-rule). |
| `rewi.access.public_license_id` and `rewi.access.public_license_ids` | `PUBLIC_LICENSE` in `ckanext/rewi_schemas/seed/plan.py`, which dev and staging use, must be one of the allowed licences | `make seed` fails, because the portal refuses the licence of the demo Public datasets |
| `scheming.dataset_schemas` in `10-packages.ini` | `scheming.dataset_schemas` in `30-research.ini` | The later fragment wins, so a schema added only to `10-packages.ini` has no effect |
| `rewi.doi.production_site_url` | The production `ckan.site_url`, when `rewi.doi.api_url` is DataCite's production API | Minting and DOI updates are refused, so a staging copy cannot repoint real DOIs |

## DOI minting

Sysadmins mint DataCite DOIs for datasets and papers
([Minting DOIs](../admin/dois.md)). It is off until REWI has a DataCite
repository: REWI can join DataCite directly, or more cheaply through a
consortium such as the Lyrasis DataCite US Community (see
[Hosting costs](costs.md)).

1. Create a **test** repository in DataCite Fabrica
   (`https://doi.test.datacite.org`). Test DOIs never resolve, so dev and
   staging always use the test API.
2. In the environment's `ckan.ini.local.d`, set `rewi.doi.enabled = true`,
   `rewi.doi.prefix` (for example `10.80000`), `rewi.doi.repository_id`
   and, for production, `rewi.doi.api_url = https://api.datacite.org` and
   `rewi.doi.production_site_url` equal to `ckan.site_url`.
3. Put the repository password in `deploy/.env` as
   `REWI_DATACITE_PASSWORD`. The portal reads it only from the environment,
   so it never appears in `ckan.ini`.
4. Restart the stack. A sysadmin's **Manage DOI** page lists any setting
   that is still missing.

DOIs are permanent, and the `rewi_doi` table records every DOI and the
tombstone each withdrawn one leads to. It is in the CKAN database, so the
nightly backup covers it. Never drop it.

## Dataset comments

The `comments` plugin (DataShades ckanext-comments, pinned in
`ckan/requirements-ext.txt`) stores the discussions in the CKAN database
(`comments_threads`, `comments_comments`, created by `ckan db upgrade`).
`rewi_access` decides who reads, posts and moderates
(`ckanext/rewi_schemas/access/comments.py`); the `ckanext.comments.*` and
`rewi.comments.*` settings are in `20-access.ini`. When you move the pin,
review that module: its tests fail if the extension adds an auth function
it does not wrap.

## Study area maps

The study area maps on dataset forms, dataset pages and project pages
draw US Census state and county outlines that the portal serves itself,
over an OpenStreetMap street map, with a **Street map / Outlines only**
switch on every map. Set `rewi.study_area.tiles_url` (in `20-access.ini`)
empty to drop the street map, so that no third party learns which area
anyone is looking at:

| Key | Default | Notes |
|---|---|---|
| `rewi.study_area.tiles_url` | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | An https tile URL template with `{z}`, `{x}` and `{y}`. Empty, or anything else, switches the street map off. |
| `rewi.study_area.tiles_attribution` | `© OpenStreetMap contributors`, linked | Shown on the map. HTML. Change it with the provider. |
| `rewi.study_area.tiles_max_zoom` | `9` | Tiles are never requested above this zoom, and values above 9 count as 9: at zoom 9 a tile covers about 80 km, so the tile server cannot follow a member or grantee into an exact site. The map itself can still zoom in, over the outlines. |

Tile requests send only the portal's origin as the Referer, which the
OpenStreetMap Foundation's [tile usage policy](https://operations.osmfoundation.org/policies/tiles/)
requires. Its servers suit a portal of this size; for heavier use, set
the URL and attribution of a commercial provider.

## Sensitive taxa

A dataset whose taxa include one on REWI's list of sensitive taxa cannot
show an exact study area (`ckanext/rewi_schemas/access/sensitive_taxa.py`).
The list is `core/vocabularies/sensitive-taxa.csv` in the REWI portal
standards, which REWI scientists maintain. `ckan/tools/vendor_rewi_standards.py`
copies it into the portal, and the portal reads the vendored copy unless
`rewi.sensitive_taxa.path` (in `20-access.ini`) names another file:

| Key | Default | Notes |
|---|---|---|
| `rewi.sensitive_taxa.path` | Empty, meaning `package_types/rewi_solar_observational_1_0_0/vocabularies/sensitive-taxa.csv` in the extension | A CSV with the columns `scientificName`, `taxonRank`, `reason`, `status` and `addedInVersion`. A `genus` row covers every species in the genus; `deprecated` rows are ignored. The file is read again when it changes (see below). If the file cannot be read, exact study areas are refused for every dataset that names taxa. |

**Does a change need a restart?**

- **Editing the list file: no.** Every CKAN process, the web server and the
  workers alike, checks the file's modification time and size each time it
  uses the list and reads it again when either changes. This is what
  happens on the dev stack, where the extension is mounted from the
  repository, and for a file that `rewi.sensitive_taxa.path` names outside
  the image.
- **Updating the list from the standards: yes.** Re-vendor the standards at
  the new commit with `ckan/tools/vendor_rewi_standards.py`. That also
  replaces the package type's schemas and profile, which CKAN reads only
  at start-up, and the workers never reload code. In production the
  vendored copy is part of the CKAN image, so the update reaches the portal
  with the next image build and deploy, which restarts CKAN and its
  workers. On the dev stack, restart CKAN and the workers after
  re-vendoring.
- **Changing `rewi.sensitive_taxa.path`: yes**, as for any setting.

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
| `licenses_group_url` | `file:///srv/app/config/licenses.json` | The `rewi-restricted-grant` and `rewi-hidden` licences |
| `ckanext.dcat.rdf.profiles` | `dcat_us_3 rewi_dcat` | E15: restricted DCAT distributions |
| `ckan.max_resource_size` | `1024` | The upload limit in MB. Caddy allows request bodies up to 1100 MB. |
