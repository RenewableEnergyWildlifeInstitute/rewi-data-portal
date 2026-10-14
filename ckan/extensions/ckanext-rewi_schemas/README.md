# ckanext-rewi_schemas

[ckanext-scheming](https://github.com/ckan/ckanext-scheming) metadata schemas for the
**REWI Research Database**, plus a small plugin that lets each resource pick an approved
Frictionless Table Schema from a dropdown instead of uploading its own.

## What it does

`ckanext-validation` validates a resource against the Table Schema held in the
resource's `schema` field, and skips any resource whose `schema` is empty — in both sync
and async mode. This package turns that free-form field into a governed choice:

1. The resource form shows a **Validation template** dropdown listing the JSON files in
   `validation_templates/`.
2. On save, `before_resource_create` / `before_resource_update` resolve the chosen key to
   that file's contents and write it into `schema`.
3. `ckanext-validation` proceeds exactly as it normally would.

The upload / URL / paste-JSON widget is removed from the form, so the UI offers only
approved templates. The API still accepts a raw `schema`, which is what admin tooling and
harvesters use.

## Layout

```
ckanext/rewi_schemas/
├── plugin.py                      # helper + IResourceController hooks
├── schemas/
│   └── rewi_dataset.json          # dataset_type: "dataset"
└── validation_templates/
    ├── site_metadata_v1.json      # STARTER — replace with real columns
    └── water_quality_sample_v1.json
```

## Adding a template

Drop a Table Schema JSON file into `validation_templates/` and restart CKAN. The dropdown
is built from disk at request time, so no schema edit is needed. The filename stem is the
stored key; the descriptor's optional top-level `title` is the label shown to users.

Templates are themselves validated: `resource_schema_validator` runs
`tableschema.validate()` over whatever gets written into `schema`, so a malformed template
fails loudly at save time rather than silently mis-validating data.

## Divergence from upstream

Kept deliberately small, so upstream changes are easy to absorb:

- `schemas/rewi_dataset.json` is `ckanext-validation`'s own
  `examples/ckan_default_schema.json` — itself a reimplementation of CKAN's stock dataset
  form — with exactly two changes:
  - one field added (`validation_template`);
  - the `schema` field keeps `"preset": "resource_schema"` and overrides **only**
    `form_snippet`. Scheming merges as `dict(preset, **field)`, so validators,
    output validators and display snippet are still inherited from upstream's preset.
- `dataset_fields` is byte-identical to upstream. The dataset form is unchanged.
- No core CKAN or plugin code is patched.

## Installing

```
pip install -e 'git+https://github.com/rewi/ckanext-rewi_schemas.git@<SHA>#egg=ckanext-rewi_schemas'
```

Add `rewi_schemas` to `ckan.plugins`, **before** `validation` — its
`before_resource_create` must populate `schema` before validation looks at it.

Then point scheming at the schema. These two settings must be written into `ckan.ini`,
**not** supplied as `CKAN___SCHEMING__*` environment variables:

```
ckan config-tool /srv/app/ckan.ini \
  "scheming.dataset_schemas=ckanext.rewi_schemas:schemas/rewi_dataset.json" \
  "scheming.presets=ckanext.scheming:presets.json ckanext.validation:presets.json"
```

Scheming reads both inside its own `update_config()`, which runs before ckanext-envvars
has copied environment variables into the config. Via env vars they resolve to nothing:
`package_types()` returns `[]`, CKAN falls back to the stock dataset form, and **no error
is logged**. Scheming's source flags this itself (`FIXME: need to read configuration in
update_config`).

`scheming.presets` overrides rather than appends, so scheming's own presets must stay
listed; the validation entry supplies `resource_schema`, `validation_options` and
`hidden_in_form`.

> Do not enable `scheming.dataset_schemas` before this package is installed. An
> unresolvable path raises `SchemingException` during plugin init, and every container
> loading `scheming_datasets` — including background workers — fails to start.

## Notes

- Schemas and templates are read at startup / request time respectively; restart CKAN
  after changing a dataset schema.
- Clearing the dropdown clears `schema`, which switches validation off for that resource.
- An unknown template key is rejected with a `ValidationError` rather than silently
  ignored, and keys cannot traverse outside `validation_templates/`.
