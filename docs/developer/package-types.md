# Package types

A **package type** is a Frictionless Data Package profile, plus one Table
Schema per **resource role**, plus an optional mapping into the Warehouse
(architecture.md 4). Adding one is how the portal grows to new kinds of
wildlife data (R8, R13, R32). A type that is only validated needs **no code
at all**: just a directory.

| Term | Meaning |
|---|---|
| `rewi_package_type` (dataset field) | The type the uploader chose. The reserved value `unvalidated` means "not a data package". |
| `rewi_resource_role` (resource field) | The file's role within the type, such as `deployments`. The reserved role `supplementary` is a file that is never validated or loaded. `blob` is given to every file of an `unvalidated` dataset. |
| `validation_template` (resource field) | `"<type_key>/<role>"`. Legacy flat stems such as `site_metadata_v1` still resolve, to `legacy_table_v1`. |

## How types are registered

```mermaid
--8<-- "docs/diagrams/package-type-registration.mmd"
```

`ckanext.rewi_schemas.registry` is loaded once at start-up and refreshed by
`ckan rewi-types reload` (or a restart). Template keys are resolved **only
by dictionary lookup** in the registry, never by turning the key into a
path, which is what keeps the path-traversal guard intact. A type that
fails any check is logged and skipped. It never takes CKAN down.

The registry module imports nothing from CKAN, so it can be loaded in plain
Python. The docs build and its tests do exactly that.

## Directory layout

```text
<key>/
  package_type.yaml        the manifest (below)
  schemas/<role>.json      one Table Schema per role
  profile/<name>.json      optional vendored Data Package profile (sha256 in the manifest)
  example/datapackage.json + one file per role   CI fixture, docs, /package-types/<key>/example.zip
  README.md                rendered at /package-types/<key> and in these docs
```

The directory name **must** equal `key`. A drop-in type (not built in) must
keep every file inside its own directory.

## The manifest contract

`package_type.yaml` is validated against
`ext/package_types/manifest.schema.json`. Every key:

| Key | Required | Type | Meaning |
|---|---|---|---|
| `key` | yes | identifier `^[a-z][a-z0-9_]*$`, max 64; not `unvalidated` | Stored in `rewi_package_type`. Never rename a type that has data: add a new key (for example `_v2`) instead. |
| `title` | yes | string | Shown in the form and on `/package-types` |
| `description` | no | string | Shown on `/package-types/<key>` |
| `version` | yes | string | Recorded with every package validation and load (`type_version`) |
| `spec` | yes | `datapackage-v1` \| `datapackage-v2` | The Data Package spec of the profile |
| `conforms_to` | no | URI or null | Published as `dct:conformsTo`. Null: the portal's `/package-types/<key>` page is used. |
| `profile` | no | `{path, sha256}` or null | Vendored profile JSON Schema. A changed file whose sha256 no longer matches is refused. |
| `resources` | yes | map role → spec | At least one. Role names `^[a-z0-9][a-z0-9._-]*$`, not `supplementary` or `blob`. They are also the Frictionless resource names. |
| `resources.<role>.schema` | yes | relative path | The Table Schema |
| `resources.<role>.schema_url` | no | URI | Canonical schema URL, written into exported descriptors |
| `resources.<role>.title` | no | string | Shown in the role choice |
| `resources.<role>.required` | no (default true) | bool | Package validation fails while a required role is missing |
| `resources.<role>.formats` | no (default `[csv]`) | list | Accepted file formats |
| `supplementary_allowed` | no (default true) | bool | Whether the `supplementary` role is offered |
| `package_checks` | no (default `[foreign_keys]`) | list | Package-level checks: built-in `foreign_keys` and `profile` (needs a profile), plus any name an `IRewiPackageType.rewi_package_checks()` plugin provides |
| `warehouse` | no | `{mapping, targets}` or null | Omit or null: validated, never loaded |
| `warehouse.mapping` | with `warehouse` | `module:function` | The load function (below) |
| `warehouse.targets` | with `warehouse` | map role → `schema.table` (or a list) | Tables the role's rows go to. Used for retraction and lineage. |
| `facility_resolution.explicit` | no | `{resource, field, pattern}` | A field holding the facility code. `pattern` is a regex with a `code` group. |
| `facility_resolution.spatial` | no | `{resource, lat, lon}` | Coordinates for spatial matching |
| `facility_resolution.spatial_match_m` | no (default 2000) | number | Match radius in metres |
| `taxon_field` | no | `{resource, field}` or null | Scientific names, resolved against GBIF and written back to `rewi_taxa` |
| `spatial_extent` | no | `{resource, lat, lon}` or null | Points from which the dataset's `spatial` and `rewi_states` are derived |
| `temporal_extent` | no | `{resource, start, end?}` or null | Fields for `temporal_start` and `temporal_end` |
| `stats` | no | `{coverage_points, effort, taxa}`, each a `schema.table` | Lets a type feed the insight marts without code (R13, R29) |
| `sync_validation_max_bytes` | no | integer or null | Files up to this size validate while the uploader waits. Fallback: `rewi.validation.sync_max_bytes` (10 MiB). |

Every field named in `taxon_field`, `spatial_extent`, `temporal_extent`
and `facility_resolution` must exist in that role's Table Schema, and every
foreign key must reference a role of the same type. A typo is therefore
caught at start-up, not in the loader.

### The load function

A warehoused type names a function with this signature:

```python
def load(conn, staging: dict[str, str], ctx: LoadContext) -> dict[str, int]:
    """conn: a SQLAlchemy connection inside the load transaction (wh_loader).
    staging: role -> name of the typed staging table (staging.r<load_id>_<role>),
             each row with a _src_row column.
    ctx: a LoadContext (ext/warehouse/loader.py), the load's identity and helpers:
         ctx.package_id, ctx.load_id, ctx.params(role) (bind parameters
         such as package_id, resource_id, owner_org_id, load_id),
         ctx.resolve_facilities(conn, role, key_column=...) -> a table of
             (src_row, facility_id, facility_match), recording unmatched keys,
         ctx.lineage_columns(), ctx.lineage_values(alias), ctx.warn(message).
    Shared SQL helpers (point(), site_role(), execute()) are in
    ext/warehouse/mappings/common.py.
    Returns rows written per target table, e.g. {'effort.survey_effort': 12}."""
```

The loader deletes the package's previous rows from every target, calls
`load`, marks the old load superseded and commits, all in one transaction.
The mapping only inserts. The shipped mappings in
`ext/warehouse/mappings/` (`camtrap_dp.py`, `movement.py`, `facility.py`,
`operations.py`, `effort.py`) are the reference.

### Code hooks

```python
from ckan import plugins
from ckanext.rewi_schemas.interfaces import IRewiPackageType


class BatTypesPlugin(plugins.SingletonPlugin):
    plugins.implements(IRewiPackageType)

    def rewi_package_type_paths(self):
        # directories holding package_type.yaml (or whose children do)
        return [os.path.join(os.path.dirname(__file__), 'package_types')]

    def rewi_package_checks(self):
        # name -> factory(package_type) returning a frictionless.Check (or a list)
        return {'bat_nights_match': lambda ptype: NightsMatchCheck()}
```

This is how a pip-installable `ckanext-rewi_pt_<x>` ships types. The
`IRewiPackageValidation.after_package_validation(package_id, status,
fingerprint, report)` hook is called after every package validation that
reaches a verdict. It is how `rewi_warehouse` triggers promotion.

## Tutorial: adding `bat_acoustic_v1`

The goal: bat researchers can upload **acoustic detector deployments** and
the **bat passes** they recorded, validated against REWI schemas. The
complete type is in this repository, under
[`docs/developer/examples/bat_acoustic_v1/`](https://github.com/rewi/rewi-data-portal/tree/main/docs/developer/examples/bat_acoustic_v1).
Its tests (`docs/tools/tests/test_examples.py`) load it with the real
registry and validate its example with Frictionless.

### 1. Design the roles

Two files, one per role:

| Role | One row per | Key |
|---|---|---|
| `detectors` | detector deployment (position, mount, nights recorded, facility) | `detector_id` |
| `passes` | detector × night × species group | (`detector_id`, `night`, `scientificName`); `detector_id` → `detectors` |

Reuse vocabulary the Warehouse already has where you can: `facility_code`,
`site_role` (`inside`/`edge`/`control`/`reference`), `scientificName`.

### 2. Write the Table Schemas

`schemas/detectors.json` (abridged):

```json
{
  "name": "detectors",
  "primaryKey": ["detector_id"],
  "missingValues": [""],
  "fields": [
    {"name": "detector_id", "type": "string", "constraints": {"required": true, "unique": true}},
    {"name": "facility_code", "type": "string", "constraints": {"pattern": "^[A-Z0-9]+(-[A-Z0-9]+)*$"}},
    {"name": "latitude", "type": "number", "constraints": {"required": true, "minimum": -90, "maximum": 90}},
    {"name": "longitude", "type": "number", "constraints": {"required": true, "minimum": -180, "maximum": 180}},
    {"name": "mount", "type": "string", "constraints": {"required": true, "enum": ["ground_pole", "met_tower", "nacelle", "tree", "other"]}},
    {"name": "deployment_start", "type": "date", "constraints": {"required": true}},
    {"name": "deployment_end", "type": "date", "constraints": {"required": true}},
    {"name": "detector_nights", "type": "integer", "constraints": {"required": true, "minimum": 0}}
  ]
}
```

`schemas/passes.json` declares the link between the files. Package
validation checks it across files, which per-file validation cannot do:

```json
"foreignKeys": [
  {"fields": ["detector_id"], "reference": {"resource": "detectors", "fields": ["detector_id"]}}
]
```

### 3. Write the manifest

```yaml
--8<-- "docs/developer/examples/bat_acoustic_v1/package_type.yaml"
```

`warehouse: null` makes this a **validated-only** type: uploads are checked
and the type appears everywhere, but nothing is loaded. The extent and
taxon blocks are still worth declaring now. They are checked against the
schemas at start-up, and they are ready for step 6.

### 4. Add an example and a README

`example/datapackage.json` lists one resource per role, with `name` equal to
the role:

```json
--8<-- "docs/developer/examples/bat_acoustic_v1/example/datapackage.json"
```

The example doubles as the CI fixture, as the download on
`/package-types/bat_acoustic_v1`, and as a template for uploaders. Check it
locally:

```sh
# --trusted: the resources reference ../schemas/, which frictionless
# otherwise refuses as an unsafe path
frictionless validate --trusted docs/developer/examples/bat_acoustic_v1/example/datapackage.json
```

Write `README.md` for uploaders: what each file holds, and what the
fields mean that are easy to get wrong. It is rendered on the type's page.

### 5. Install it

Pick one of these:

=== "Drop-in directory (no code)"

    Copy the directory somewhere the CKAN containers can read, and list
    its parent in a fragment, for example `10-packages.ini`:

    ```ini
    rewi.package_types.extra_paths = /srv/app/package_types
    ```

    Mount or copy `bat_acoustic_v1/` into `/srv/app/package_types/` in
    the `ckan`, `ckan-worker` and `ckan-worker-evidence` services. Every
    process that validates must see the same types.

=== "Built in"

    Move the directory to
    `ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/package_types/bat_acoustic_v1/`
    and rebuild the image. Its README then also appears in these docs
    under [Built-in package types](package-types/index.md), generated
    automatically.

=== "Plugin package"

    Ship it in a `ckanext-rewi_pt_bat` distribution whose plugin
    implements `IRewiPackageType.rewi_package_type_paths()`, as shown
    above, and add the plugin to `ckan.plugins`.

Then reload and check it:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-types reload
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-types list
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-types validate-examples bat_acoustic_v1
```

If the type is missing from `list`, the CKAN log says why it was skipped.

Open `/package-types/bat_acoustic_v1`, then create a dataset with the type
**Bat acoustic monitoring (REWI bat acoustic v1)** and upload the two
example files with the roles `detectors` and `passes`. Both files validate
on upload (they are under 10 MB), and the dataset then shows **Package
validation: success**. Try breaking the foreign key: change `det-01` to
`det-99` in `passes.csv` and upload it again. The package report names the
row and the missing reference.

### 6. Optional: load it into the Warehouse

Loading needs three more things, reviewed like any other Warehouse
change:

1. **Target tables.** Effort fits the existing `effort.survey_effort`
   (`method = 'acoustic'`, `effort_unit = 'detector_nights'`). Passes need a
   new table, for example `acoustic.bat_pass`. Add it with an alembic
   revision in `ext/warehouse/alembic/versions/`: the lineage columns
   (`package_id`, `resource_id`, `owner_org_id`, `load_id`, `src_row`), a
   surrogate key, `UNIQUE (package_id, ...)`, `ENABLE` + `FORCE ROW LEVEL
   SECURITY` with the `loader_all` and `analyst_read` policies, and grants
   to `wh_loader` and `wh_analyst` (architecture.md 1.3, 1.4).
2. **A mapping**, for example `ext/warehouse/mappings/bat_acoustic.py`,
   with `load(conn, staging, ctx)`. Copy the structure of
   `mappings/effort.py`: resolve facilities from `detectors`, insert
   `core.site` rows, insert one `effort.survey_effort` row per detector,
   then one pass row per `passes` row, joining on `detector_id`.
3. **The manifest block**:

    ```yaml
    warehouse:
      mapping: ckanext.rewi_schemas.warehouse.mappings.bat_acoustic:load
      targets:
        detectors: effort.survey_effort
        passes: acoustic.bat_pass
    stats:
      coverage_points: effort.survey_effort
      effort: effort.survey_effort
    ```

Add a test in `ext/tests/warehouse/` that promotes the example package and
checks the row counts. Then run `ckan rewi-warehouse rebuild --package <id>`
on staging for any dataset uploaded before the change.

### 7. Document it

If the type is built in, its page appears under
[Built-in package types](package-types/index.md) without any docs edit.
Add a row to the type table in
[Uploading data](../user/uploading.md#1-choose-a-package-type) so uploaders
can find it.
