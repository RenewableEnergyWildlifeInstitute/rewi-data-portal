# ckanext-rewi_schemas

The CKAN side of the **REWI unified wildlife data portal**: one distribution that holds
every REWI CKAN plugin. The design is in [`docs/architecture.md`](../../../docs/architecture.md);
this README covers installing the distribution and the `rewi_schemas` plugin, which handles
data-package types and validation (R8–R11, R13, R32).

| Plugin (`ckan.plugins`) | Package | What it does |
|---|---|---|
| `rewi_schemas` | `ckanext.rewi_schemas.plugin` | Data-package type registry, resource and package validation, unvalidated blobs |
| `rewi_access` | `ckanext.rewi_schemas.access.plugin` | Access tiers, download gating, Restricted Access requests and grants, embargoes, consent to contribute, audit |
| `rewi_research` | `ckanext.rewi_schemas.research.plugin` | Research projects and papers, unified search |
| `rewi_warehouse` | `ckanext.rewi_schemas.warehouse.plugin` | Wildlife Evidence Warehouse loader |
| `rewi_dcat` | `ckanext.rewi_schemas.dcat.plugin` | DCAT publishing and harvesting |
| `rewi_theme` | `ckanext.rewi_schemas.theme.plugin` | rewi.org styling |
| `rewi_insights` | `ckanext.rewi_schemas.insights.plugin` | Coverage maps and dashboards |
| `rewi_apps` | `ckanext.rewi_schemas.apps.plugin` | App gallery and app authentication |
| `rewi_seed` | `ckanext.rewi_schemas.seed.plugin` | Demo and test data |

The `ckan.rdf.profiles` entry point `rewi_dcat` registers the DCAT profile.

## Data-package types (`rewi_schemas`)

Uploaders choose a **data-package type** for each dataset (`rewi_package_type`) and a
**role** for each file (`validation_template`, e.g. `camtrap_dp_1_0_2/observations`). The
role selects an approved Frictionless Table Schema, so every file is checked when it is
uploaded or changed, and the files are then checked together as one Data Package (R11, R32).

| Key | Files (roles) | Loaded into the Warehouse |
|---|---|---|
| `camtrap_dp_1_0_2` | `deployments`, `media`, `observations` (TDWG Camtrap DP 1.0.2, vendored byte for byte) | yes |
| `rewi_movement_v1` | `reference-data`, `gps` (Movebank attribute names) | yes |
| `rewi_facility_v1` | `facilities`, `characteristics`, `infrastructure` (unlisted: sysadmins only) | yes |
| `rewi_operations_v1` | `schedule` | yes |
| `rewi_observational_1_0_0` | REWI Observational 1.0.0, vendored from rewi_portal-standards (`sites`, `sampling_locations`, `surveys`, `observations` and more) | yes: `renewable_wildlife_obs.*` |
| `rewi_passive_acoustic_1_0_0` | REWI Passive Acoustic 1.0.0, vendored from rewi_portal-standards (`deployments`, `recordings`, `classification_runs`, `identifications` and more) | no: validated and stored only |
| `rewi_camera_trap_1_0_0` | REWI Camera Trap 1.0.0, vendored from rewi_portal-standards (`deployments`, `media`, `classification_runs`, `identifications` and more); preferred to `camtrap_dp_1_0_2` for new camera data | no: validated and stored only |
| `unvalidated` | any file | no: stored as a file only |

Every type also accepts `supplementary` files (protocols, reports, photos), which are stored
but never validated or loaded. The list, each type's README, its schemas and an example
package are published at `/package-types` and through the anonymous API actions
`rewi_package_type_list` and `rewi_package_type_show`.

### What happens on save

1. `before_resource_create`/`update` resolves the chosen role **only by registry lookup**,
   writes the role's Table Schema into the resource `schema` field (which ckanext-validation
   reads) and sets `rewi_resource_role`. The original template-picker contract still holds:
   - an absent `validation_template` leaves `schema` untouched;
   - an empty one (or `supplementary`) sets `schema` to `''`;
   - an unknown one raises `ValidationError({'validation_template': [...]})`;
   - keys never become file paths, so `../x` is just an unknown key.
2. ckanext-validation (qld-gov-au fork @ `ea14c1cbab50`) validates the file. `rewi_schemas`
   implements `IDataValidation.set_create_mode`/`set_update_mode`: files up to the type's
   `sync_validation_max_bytes` (fallback `rewi.validation.sync_max_bytes`, 10 MiB) validate
   **synchronously**, so the uploader sees errors on the form; larger files validate in the
   background.
3. The dataset and resource after-hooks compute a **fingerprint** of the data (sha1 over each
   resource's id, last_modified, size, validation status, template and url, plus the type).
   Metadata-only edits leave it unchanged. When it changes, `validate_package` is queued on
   the `evidence` queue as `rewi-validate-<package_id>`; a newer change replaces a queued job.
4. `validate_package` waits until no file is still being validated, validates the files as
   one Data Package with frictionless (cross-table foreign keys, required files, the type's
   profile), appends a `rewi_package_validation` row, writes
   `rewi_package_validation_status`/`rewi_package_validated_at` with
   `context['rewi_internal'] = True`, and calls every `IRewiPackageValidation` implementer.
   The Warehouse promotion hangs off that call.

The latest report is at `/dataset/<id>/package-validation` and from the action
`rewi_package_validation_show`.

### Unvalidated data (R8–R10)

Choosing "Other data – not a data package (unvalidated)" accepts any file. The uploader must
tick `rewi_unvalidated_ack` (not required for harvested records, which have
`rewi_harvest_source`). Such files:

- carry the warning in `templates/rewi/snippets/unvalidated_warning.html` on the dataset page,
  the resource page and search results;
- get `schema = ''` and the role `blob`, whatever the client sends;
- are never validated (`IDataValidation.can_validate`), never loaded into the datastore
  (`IXloader.can_upload`) and never loaded into the Warehouse.

### Adding a package type (R8, R13)

No code change is needed. A type is a directory:

```
my_type_v1/
  package_type.yaml        # checked against package_types/manifest.schema.json
  schemas/<role>.json      # one Frictionless Table Schema per role
  profile/...json          # optional; its sha256 goes in the manifest
  example/datapackage.json # plus one example file per role
  README.md                # shown at /package-types/my_type_v1
```

Put it in a directory listed in `rewi.package_types.extra_paths`, or ship it in a
pip-installable plugin that implements `IRewiPackageType.rewi_package_type_paths()`
(`IRewiPackageType.rewi_package_checks()` adds custom frictionless checks). Then run
`ckan rewi-types validate-examples` and restart CKAN. A type that fails any load-time check
is logged and skipped; it never stops CKAN from starting. `warehouse.mapping` names a
`module:load` callable for the Warehouse loader; omit it (or set `warehouse: null`) for a
type that is validated but not warehoused.

### Importing a data package

Editors can upload a `datapackage.json` or a `.zip` (as written by camtraptor, Agouti or
movepub) at `/dataset/<id>/import-package`, or through `rewi_package_import`. One resource
is created per descriptor resource; its role is the resource `name` when that is a role of
the type, otherwise `supplementary`.

### Commands

```
ckan rewi-types list                # loaded types and any that failed to load
ckan rewi-types reload              # re-scan in this process
ckan rewi-types validate-examples   # CI: every type's example must pass
ckan db upgrade -p rewi_schemas     # creates rewi_package_validation
```

## Installing

The image installs this distribution with `pip install -e`. Add the plugins to
`ckan.plugins` with `rewi_schemas` **before** `validation`: its `before_resource_create` must
fill `schema` before ckanext-validation reads it. The full list and order are in
`ckan/config/ckan.ini.d/00-base.ini`.

`ckan/config/ckan.ini.d/10-packages.ini` writes the scheming keys into `ckan.ini`:

```
scheming.dataset_schemas = ckanext.rewi_schemas:schemas/rewi_dataset.json
scheming.presets = ckanext.scheming:presets.json ckanext.validation:presets.json
                   ckanext.rewi_schemas:schemas/rewi_presets.json
```

(`30-research.ini` adds the project and paper schemas to `scheming.dataset_schemas`.)
These keys must be written into `ckan.ini`, **not** supplied as `CKAN___SCHEMING__*`
environment variables. Scheming reads them inside its own `update_config()`, before
environment variables are applied, and silently falls back to the stock dataset form.
`scheming.presets` overrides rather than appends, so scheming's and validation's presets
must stay listed.

`rewi_dataset.json` names validators that other REWI plugins register (`rewi_tier_*`,
`rewi_aggregate_default`, `rewi_generalize_spatial`, `rewi_require_upload_for_restricted`
from `rewi_access`; `rewi_can_link_project`, `rewi_research_project_required` and the
`rewi_project_choices` helper from `rewi_research`). Those plugins must be enabled with it.

### Configuration

| Key | Default | Meaning |
|---|---|---|
| `rewi.package_types.extra_paths` | (none) | Extra directories holding package types, space-separated |
| `rewi.validation.sync_max_bytes` | `10485760` | Sync/async threshold for types that set none |
| `rewi.validation.pending_retry_seconds` | `15` | Wait before re-checking files still being validated |
| `rewi.validation.pending_max_attempts` | `40` | Re-checks before waiting for the next change |
| `rewi.validation.package_job_timeout` | `1800` | rq timeout of one package validation |
| `rewi.validation.package_limit_errors` | `1000` | frictionless `limit_errors` for package validation |
| `rewi.package_import.max_bytes` | `1073741824` | Largest import (uncompressed) |

ckanext-validation at the pinned fork reads only `ckanext.validation.run_on_create_async`
and `run_on_update_async` (both `true`); there are no `run_on_*_sync` keys.

## Tests

```
pytest --ckan-ini=test.ini ckanext/rewi_schemas/tests/packages
```

The registry, package-validation, fingerprint and schema-file tests are plain Python and
run anywhere frictionless, jsonschema and PyYAML are installed. The others need the CKAN
test stack (PostgreSQL, Solr, Redis) with ckanext-scheming and the ckanext-validation fork
installed; they load only `rewi_schemas scheming_datasets validation` and a copy of
`rewi_dataset.json` without the other plugins' validators (`tests/packages/schema_fixture.py`).

## History

This distribution began as a ckanext-scheming schema plus a resource-level template picker
(`validation_templates/`). Those starter templates lived on for a while as the roles of
`legacy_table_v1`; both were removed on 2026-12-08. The standalone repository it was
imported from is now [rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards).
`schemas/research_project_group.json` is retired: research projects are now a dataset type
(`schemas/rewi_project.json`, architecture.md section 7).
