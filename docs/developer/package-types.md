# Package types

A *package type* is a Frictionless Data Package profile, plus one Table
Schema per *resource role*, plus an optional mapping into the Warehouse.
Adding one is how the portal grows to new kinds of wildlife data ([R8](../requirements.md#r8 "New package types, and data that is not a package"), [R13](../requirements.md#r13 "More package types later"),
[R32](../requirements.md#r32 "Frictionless data packages, not Trapper")). A type that is only validated needs no code, just a directory. The
design is in the architecture's
[Data-package-type plugin contract](../architecture.md#4-data-package-type-plugin-contract).
This page explains how types are registered, walks through adding one,
and ends with the manifest reference.

Three fields record a dataset's type and its files' roles:

| Field | On | Meaning |
|---|---|---|
| `rewi_package_type` | Dataset | The type the uploader chose. The reserved value `unvalidated` means "not a data package". |
| `rewi_resource_role` | Resource | The file's role within the type, such as `deployments`. The reserved role `supplementary` is never validated or loaded. Every file of an `unvalidated` dataset gets the role `blob`. |
| `validation_template` | Resource | `<type_key>/<role>`, or `supplementary`. |

## How types are registered

The registry, `ckanext.rewi_schemas.registry`, reads the built-in types
first, then `rewi.package_types.extra_paths`, then `IRewiPackageType`
plugins. The first type with a given key wins. A type that fails any
check is logged and skipped, and never takes CKAN down.

```mermaid
--8<-- "docs/diagrams/package-type-registration.mmd"
```

Each CKAN process loads the registry once, at start-up, so a new or
changed type reaches the web and worker processes only when they
restart. Template keys are resolved only by dictionary lookup in the
registry, never by turning the key into a path. This keeps the
path-traversal guard intact.

The registry module imports nothing from CKAN, so it can be loaded in
plain Python. The docs tooling tests load it that way.

## Directory layout

A type is one directory, whose name must equal its `key`:

```text
<key>/
  package_type.yaml        the manifest
  schemas/<role>.json      one Table Schema per role
  profile/<name>.json      optional vendored Data Package profile (sha256 in the manifest)
  example/datapackage.json + one file per role   CI fixture, docs, /package-types/<key>/example.zip
  README.md                rendered at /package-types/<key> and in these docs
```

A drop-in type, one that is not built in, must keep every file inside its
own directory.

## Tutorial: adding `bat_acoustic_v1`

In this tutorial, you add a type for bat acoustic monitoring. Bat
researchers use it to upload their detector deployments and the bat
passes the detectors recorded. The complete type is in
[`docs/developer/examples/bat_acoustic_v1/`](https://github.com/RenewableEnergyWildlifeInstitute/rewi-data-portal/tree/main/docs/developer/examples/bat_acoustic_v1).
Its tests, in `docs/tools/tests/test_examples.py`, load it with the real
registry and validate its example with Frictionless. Steps 5 and 6 need a
running dev stack.

### 1. Designing the roles

The type has two roles, one file each:

| Role | One row per | Key |
|---|---|---|
| `detectors` | Detector deployment, with position, mount, nights recorded and facility | `detector_id` |
| `passes` | Detector, night and species group | `detector_id`, `night`, `scientificName`. `detector_id` references `detectors`. |

Reuse vocabulary the Warehouse already has where you can: `facility_code`,
`site_role` (`inside`, `edge`, `control`, `reference`) and
`scientificName`.

### 2. Writing the Table Schemas

`schemas/detectors.json`, abridged:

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

### 3. Writing the manifest

[The manifest contract](#the-manifest-contract) describes every key.

```yaml
--8<-- "docs/developer/examples/bat_acoustic_v1/package_type.yaml"
```

`warehouse: null` makes this a validated-only type. Uploads are checked
and the type appears everywhere, but nothing is loaded. The extent and
taxon blocks are still worth declaring now. They are checked against the
schemas at start-up, and they are ready for step 6.

### 4. Adding an example and a README

`example/datapackage.json` lists one resource per role, with `name` equal
to the role:

```json
--8<-- "docs/developer/examples/bat_acoustic_v1/example/datapackage.json"
```

The example is also the CI fixture, the download on
`/package-types/bat_acoustic_v1`, and a template for uploaders. Check it
locally:

```sh
frictionless validate --trusted docs/developer/examples/bat_acoustic_v1/example/datapackage.json
```

`--trusted` is needed because the resources reference `../schemas/`, which
Frictionless otherwise refuses as an unsafe path.

Write `README.md` for uploaders. It says what each file holds, and what
the easily misread fields mean. The portal renders it on the type's page.

### 5. Installing the type

Install the type in one of three ways:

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
    and rebuild the image. Its README then also appears under
    [Built-in package types](package-types/built-in.md), with no docs edit.

=== "Plugin package"

    Ship it in a `ckanext-rewi_pt_bat` distribution whose plugin
    implements `IRewiPackageType.rewi_package_type_paths()`, as shown in
    [Plugin interfaces](#plugin-interfaces). Add the plugin to
    `ckan.plugins` and `CKAN__PLUGINS`, as described in
    [Plugin order](plugins-and-hooks.md#plugin-order).

Then check the type on your dev stack, and restart the processes that
use it:

```sh
REWI_ENV=dev deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-types reload
REWI_ENV=dev deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini rewi-types validate-examples bat_acoustic_v1
REWI_ENV=dev deploy/bin/compose.sh restart ckan ckan-worker ckan-worker-evidence
```

`reload` re-scans the sources and lists every type, followed by each
skipped directory and the reason. It does not change the running
processes, which is why they are restarted.

Open `/package-types/bat_acoustic_v1`, then create a dataset with the
type **Bat acoustic monitoring (REWI bat acoustic v1)**. Upload the two
example files with the roles `detectors` and `passes`. Both validate on
upload, because they are under 10 MiB, and the dataset's **Data package**
box shows **Valid data package**. Then change `det-01` to `det-99` in
`passes.csv` and upload it again. The dataset shows
**Failed package validation**, and the report names the row and the
missing reference.

### 6. Loading the type into the Warehouse

This step is optional. Loading needs three more things, reviewed like any
other Warehouse change:

1. Target tables, added by an alembic revision in
   `ext/warehouse/alembic/versions/`: a schema such as `acoustic` with
   `acoustic.detector` and `acoustic.bat_pass`. Give them the lineage
   columns, keys, row security and grants listed in
   [Conventions](warehouse-schema.md#conventions). Effort is never a
   separate table or type: it is derived from the package it belongs to.
   Store each detector's nights recorded on `acoustic.detector`, and add a
   view `effort.v_acoustic_effort` (detector-nights) to `effort.v_all_effort`,
   as `effort.v_plot_effort` does for REWI Observational surveys.
2. A mapping, such as `ext/warehouse/mappings/bat_acoustic.py`, with a
   [load function](#the-load-function). Copy the structure of
   `mappings/camtrap_dp.py`. Resolve facilities from `detectors`, insert
   `core.site` rows and one `acoustic.detector` row per detector, then
   one pass row per `passes` row, joined on `detector_id`.
3. A `warehouse` block in the manifest, in place of `warehouse: null`:

    ```yaml
    warehouse:
      mapping: ckanext.rewi_schemas.warehouse.mappings.bat_acoustic:load
      targets:
        detectors: [acoustic.detector, core.site]
        passes: acoustic.bat_pass
    stats:
      coverage_points: acoustic.detector
      effort: effort.v_acoustic_effort
    ```

Add a test in `ext/tests/warehouse/` that promotes the example package and
checks the row counts. Then run `ckan rewi-warehouse rebuild --package <id>`
on staging for every dataset uploaded before the change.

### 7. Documenting the type

A built-in type's page appears under
[Built-in package types](package-types/built-in.md) without any docs edit.
Add a row to the type table in
[Uploading data](../user/uploading.md#choosing-a-package-type), so that
uploaders can find the type.

## The manifest contract

`package_type.yaml` is validated against
`ext/package_types/manifest.schema.json`.

| Key | Required | Type | Meaning |
|---|---|---|---|
| `key` | Yes | Identifier `^[a-z][a-z0-9_]*$`, at most 64 characters, not `unvalidated` | Stored in `rewi_package_type`. Never rename a type that has data. Add a new key, such as `<name>_v2`, instead. |
| `title` | Yes | String | Shown in the form and on `/package-types`. |
| `description` | No | String | Shown on `/package-types/<key>`. |
| `version` | Yes | String | Recorded as `type_version` with every package validation and load. |
| `spec` | Yes | `datapackage-v1` or `datapackage-v2` | The Data Package spec of the profile. |
| `conforms_to` | No | URI or null | Published as `dct:conformsTo`. If null, the portal's `/package-types/<key>` page is used. |
| `profile` | No | `{path, sha256}` or null | The vendored profile JSON Schema. A changed file whose sha256 no longer matches is refused. |
| `resources` | Yes | Map of role to spec | At least one. Role names match `^[a-z0-9][a-z0-9._-]*$`, are not `supplementary` or `blob`, and are also the Frictionless resource names. |
| `resources.<role>.schema` | Yes | Relative path | The Table Schema. |
| `resources.<role>.schema_url` | No | URI | The canonical schema URL, written into exported descriptors. |
| `resources.<role>.title` | No | String | Shown in the role choice. |
| `resources.<role>.required` | No, default true | Boolean | Package validation fails while a required role is missing. |
| `resources.<role>.formats` | No, default `[csv]` | List | The accepted file formats. |
| `supplementary_allowed` | No, default true | Boolean | Whether the `supplementary` role is offered. |
| `listed` | No, default true | Boolean | `false` hides the type from the dataset form, the import form and the `/package-types` list for everyone but sysadmins. The type stays valid: datasets that have it keep it (and see it in their own form), the API accepts it, and its page is reachable by URL. `rewi_facility_v1` is unlisted. |
| `package_checks` | No, default `[foreign_keys]` | List | Package-level checks: the built-in `foreign_keys`; `profile`, which needs a profile; `unique_keys`, which enforces Table Schema `uniqueKeys` (frictionless 5.18 ignores them); `exclusive_minimum`, which rejects a value equal to a field's `rewi:exclusiveMinimum`; plus any check an `IRewiPackageType` plugin provides. |
| `warehouse` | No | `{mapping, targets}` or null | If omitted or null, the type is validated but never loaded. |
| `warehouse.mapping` | With `warehouse` | `module:function` | The [load function](#the-load-function). |
| `warehouse.targets` | With `warehouse` | Map of role to `schema.table`, or to a list | The tables the role's rows go to. Retraction and lineage use them. |
| `facility_resolution.explicit` | No | `{resource, field, pattern}` | A field holding the facility code. `pattern` is a regular expression with a `code` group. |
| `facility_resolution.spatial` | No | `{resource, lat, lon}` | Coordinates for spatial matching. |
| `facility_resolution.spatial_match_m` | No, default 2000 | Number | The match radius in metres. |
| `taxon_field` | No | `{resource, field}` or null | Scientific names, resolved against GBIF and written back to `rewi_taxa`. |
| `spatial_extent` | No | `{resource, lat, lon}` or null | The points from which the dataset's `spatial` and `rewi_states` are derived. |
| `temporal_extent` | No | `{resource, start, end}` or null, `end` optional | The fields for `temporal_start` and `temporal_end`. |
| `stats` | No | `{coverage_points, effort, taxa}`, each a `schema.table` | Lets the type feed the insight marts without code ([R13](../requirements.md#r13 "More package types later"), [R29](../requirements.md#r29 "Room for new visualizations and apps")). |
| `sync_validation_max_bytes` | No | Integer or null | Files up to this size validate while the uploader waits. The fallback is `rewi.validation.sync_max_bytes`, 10 MiB by default. |

Every field named in `taxon_field`, `spatial_extent`, `temporal_extent`
and `facility_resolution` must exist in that role's Table Schema. Every
foreign key must reference a role of the same type. A typo is therefore
caught at start-up, not in the loader.

### The load function

A warehoused type names its load function in `warehouse.mapping`. The
loader deletes the package's previous rows from every target, calls the
function, marks the old load superseded, and commits, all in one
transaction. The function only inserts:

```python
def load(conn, staging: dict[str, str], ctx: LoadContext) -> dict[str, int]:
    ...
```

| Name | Meaning |
|---|---|
| `conn` | A SQLAlchemy connection inside the load transaction, as `wh_loader`. |
| `staging` | Role to typed staging table, `staging.r<load_id>_<role>`, whose rows have a `_src_row` column. |
| `ctx` | A `LoadContext` (`ext/warehouse/loader.py`). |
| Return value | Rows written per target table, such as `{'renewable_wildlife_obs.survey': 12}`. |

| `LoadContext` member | Meaning |
|---|---|
| `package_id`, `load_id` | The load's identity. |
| `params(role)` | Bind parameters such as `package_id`, `resource_id`, `owner_org_id` and `load_id`. |
| `resolve_facilities(conn, role, key_column=...)` | Returns a table of `(src_row, facility_id, facility_match)`, and records unmatched keys. |
| `taxa_table(conn)` | Returns a temporary table of `(verbatim_name, taxon_id)`. |
| `lineage_columns()`, `lineage_values(alias)` | SQL fragments for the lineage columns. |
| `warn(message)` | Records a warning for the load. |

Shared SQL helpers, such as `point()`, `site_role()` and `execute()`, are
in `ext/warehouse/mappings/common.py`. The shipped mappings in
`ext/warehouse/mappings/` are the reference: `camtrap_dp.py`,
`movement.py`, `facility.py`, `operations.py` and `rewi_observational.py`.
`rewi_observational.py` shows a mapping that adds its own resolution column
(the `EIA-<code>` reference of each location's site) before calling
`resolve_facilities`, and fills empty tables for optional roles the
package did not upload.

## Types vendored from the REWI portal standards

`rewi_observational_1_0_0`, `rewi_passive_acoustic_1_0_0` and `rewi_camera_trap_1_0_0`
are not written here. They are the REWI Observational, REWI Passive Acoustic and REWI
Camera Trap profiles from the REWI
portal standards, which live in the
[rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards)
repository. There, `core/manifest.yaml` describes REWI core (shared table schemas,
vocabularies and rules) and each profile has a `profiles/<id>/manifest.yaml` that lists
its tables and says whether each table's schema comes from core or from the profile.
Each type directory holds a byte-for-byte copy of one profile at a pinned commit,
flattened so that it looks like any other type directory:

| Path in the type directory | What it is |
|---|---|
| `<profile id>-profile.bundled.json`, `schemas/`, `vocabularies/`, `rules/`, `LICENSE` | The vendored files. `schemas/` holds the table schema of every table the profile lists, from core or from the profile; `vocabularies/` holds every core vocabulary; `rules/` the core and profile rules. Never edit them. |
| `workbooks/` | Vendored: the standards' Excel data-entry template and filled example, offered for download on `/package-types/<key>` (see [Entering data in Excel](../user/excel-template.md)). Never edit them. |
| `SHA256SUMS` | The sha256 of every vendored file. |
| `VENDORED_FROM` | The repository, the commit, the profile, the source path of every vendored file, and the sha256 of `checks.py`. |
| `package_type.yaml` | Written by hand once; the vendoring script updates the commit and the profile sha256. |
| `example/` | Generated: the standards' example plus a header-only CSV for every unused role. |
| `README.md` | Written here: what the portal checks and how access works. |

The profile is the standards' **bundled** profile, which embeds the core profile and the
definitions it references, so profile validation never fetches `https://standards.rewi.org/`.
`ext/packages/standard_checks.py` is the standards' `scripts/checks.py`, copied verbatim
under a header, and provides the `unique_keys` and `exclusive_minimum` checks.

To move to a new commit of the standards:

```
python ckan/tools/vendor_rewi_standards.py --from ~/dev/rewi_portal-standards --ref <commit>
docker exec rewi-ckan-1 rewi-test ckanext/rewi_schemas/tests/packages -q
```

The script vendors every type in its `TYPES` table (portal key, profile id, example)
from the same commit, because the types share `packages/standard_checks.py`;
`--type <key>` limits it to one. To add a profile, write its `package_type.yaml` and
`README.md` by hand, add it to `TYPES` and run the script. After vendoring, the script
compares each `package_type.yaml` with the profile's manifest: it exits non-zero and
lists the edits to make when a table was added or removed, a schema URL changed, or
the bundle name or `conforms_to` changed.

The tests check every vendored file against `SHA256SUMS`, the checks module against the
sha256 in `VENDORED_FROM`, and each role's `schema_url` against the profile. A new **major**
version of a standard needs a new type key (for example `rewi_observational_2_0_0`),
because the type of a dataset with data cannot change.

Table Schema fields marked `rewi:sensitive` or `rewi:generalize` make a type's
`protected_fields`. The portal cannot yet withhold or round single columns, so
`rewi_tier_protected_fields` refuses the **Public** tier for such a type.

## Plugin interfaces

A pip-installable `ckanext-rewi_pt_<x>` ships types through
`IRewiPackageType`:

```python
import os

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

A manifest turns on a check from `rewi_package_checks()` by listing its
name in `package_checks`.

`IRewiPackageValidation.after_package_validation(package_id, status,
fingerprint, report)` is called after every package validation that
reaches a verdict. It is how `rewi_warehouse` triggers promotion.
