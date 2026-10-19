# Plugins and hooks

All of the portal's CKAN code lives in one distribution,
`ckanext-rewi_schemas`, as nine plugins plus one RDF profile, declared in
its `setup.py`. `ext/` is
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/`.

## Plugin inventory

| Plugin | Class | CKAN interfaces | Does |
|---|---|---|---|
| `rewi_theme` | `theme.plugin:RewiThemePlugin` | IConfigurer, IConfigDeclaration, ITemplateHelpers, IClick | REWI styling (R7), header and footer, `ensure-pages` |
| `rewi_access` | `access.plugin:RewiAccessPlugin` | IConfigurer, IConfigDeclaration, IValidators, IAuthFunctions, IActions, IPackageController, IMiddleware, ISignal, IClick, IBlueprint, ITemplateHelpers | Tiers, the download gate, requests and grants, membership requests, flat organizations, audit, governance tab |
| `rewi_research` | `research.plugin:RewiResearchPlugin` | IConfigurer, IConfigDeclaration, ITemplateHelpers, IValidators, IActions, IAuthFunctions, IBlueprint, IClick, IPackageController | Projects and papers (R5), `/search` (R16), Crossref, `rewi-papers import` |
| `rewi_insights` | `insights.plugin:RewiInsightsPlugin` | IConfigurer, IConfigDeclaration, IActions, IAuthFunctions, IBlueprint, IClick, ITemplateHelpers, IRewiInsight | Marts, `/insights*`, the org dashboard (R15, R23–R25) |
| `rewi_apps` | `apps.plugin:RewiAppsPlugin` | IConfigurer, IConfigDeclaration, IBlueprint, ITemplateHelpers | `/apps` gallery, `/rewi/app-auth/<slug>` (R29) |
| `rewi_dcat` | `dcat.plugin:RewiDcatPlugin` | IConfigurable, IConfigDeclaration, IActions, IAuthFunctions, IClick, IDCATRDFHarvester, IDCATURIGenerator | Harvest hooks, crosswalk actions (R14) |
| `rewi_warehouse` | `warehouse.plugin:RewiWarehousePlugin` | IConfigurer, IConfigDeclaration, IPackageController, IActions, IAuthFunctions, IBlueprint, IClick, IRewiPackageValidation | Catalog mirror, promotion, dossier (R3, R10) |
| `rewi_schemas` | `plugin:RewiSchemasPlugin` | IConfigurer, IConfigurable, IConfigDeclaration, ITemplateHelpers, IValidators, IActions, IAuthFunctions, IBlueprint, IClick, IResourceController, IPackageController, IDataValidation, IXloader | Package types, template resolution, sync and async validation, package validation (R8–R11, R13, R32) |
| `rewi_seed` | `seed.plugin:RewiSeedPlugin` | IClick, IConfigDeclaration | Demo data. Dev and staging only. |
| *(profile)* `rewi_dcat` | `dcat.profiles:RewiDCATProfile` (entry point group `ckan.rdf.profiles`) | ckanext-dcat `RDFProfile` | The REWI crosswalk, layered after `dcat_us_3` |

**Plugin order matters.** For IConfigurer and templates, the plugin listed
first wins. `rewi_theme` is first so its templates override everyone's, and
`rewi_schemas` comes before `validation`:

```text
ckan.plugins = rewi_theme rewi_access rewi_research rewi_insights rewi_apps rewi_dcat
               rewi_warehouse rewi_schemas
               scheming_datasets validation activity datastore xloader datatables_view
               harvest dcat dcat_rdf_harvester dcat_json_harvester structured_data
               spatial_metadata spatial_query pages tracking image_view text_view
```

### REWI's own interfaces

| Interface | Module | Methods |
|---|---|---|
| `IRewiPackageType` | `ext/interfaces.py` | `rewi_package_type_paths() -> list[str]`, `rewi_package_checks() -> dict[str, factory]` |
| `IRewiPackageValidation` | `ext/interfaces.py` | `after_package_validation(package_id, status, fingerprint, report)` |
| `IRewiInsight` | `ext/apps/interfaces.py` | `rewi_insights() -> [{slug, title, blueprint or url, access, icon, ...}]` |

### Shared contracts

- **Internal patches** pass `context['rewi_internal'] = True`. The
  fingerprint and promotion hooks ignore them, which is what stops the
  package-validation job from re-triggering itself.
- **Job queues:** `default` (resource validation, xloader, mail) on
  `ckan-worker`; `evidence` (package validation `rewi-validate-<id>`,
  promotion `rewi-promote-<id>`, retraction, mart refresh `rewi-marts`) on
  `ckan-worker-evidence`.
- **Audit:** `ckanext.rewi_schemas.access.audit.write_audit(actor_id,
  action, object_type, object_id, org_id, detail)` writes a `rewi_audit`
  row. Call it for anything core activity does not record.
- **Migrations:** CKAN-database tables use alembic under
  `ext/migration/rewi_schemas/` and `ext/migration/rewi_access/`. This is
  where CKAN 2.11 resolves `ckan db upgrade -p <plugin>`: it trims the
  plugin class's directory back to the first package under `ckanext/` and
  appends `migration/<plugin>/`. Warehouse DDL lives in
  `ext/warehouse/alembic/` and runs with `ckan rewi-warehouse upgrade`.

## Enforcement points E1–E16

Every rule that keeps data where it belongs, and where it is enforced
(architecture.md 6.4):

| # | Point | Hook / setting | Rule |
|---|---|---|---|
| E1 | Metadata visibility | Core `DefaultPermissionLabels`, driven by `private` (set by `rewi_tier_to_private`) | PUBLIC and META-ONLY are anonymous (R2); PRIVATE is org-only |
| E2 | File and redirect download | `IMiddleware.make_middleware` wraps every view function that *is* `ckan.views.resource.download` (`resource.download`, `dataset_resource.download`, `project_resource.download`, `paper_resource.download`) | Anonymous → `/user/login?came_from=`; denied → 403; success → `rewi_download_event` |
| E3 | Auth `rewi_resource_download` | `IAuthFunctions` (**not** anonymous-allowed) | Real `package_id` from the `Resource` row. Sysadmin or any org role: allow. PUBLIC: logged in. META-ONLY: active grant. PRIVATE: deny. |
| E4 | URL redaction | `IPackageController.after_dataset_show` (skipped under `ignore_auth`); chained `package_search`, `resource_search` and `current_package_list_with_resources` (`access/redaction.py`) | `resource.url` becomes the gated `/download` URL whenever E3 would deny. `resource_search` refuses `url:` queries from non-sysadmins, since a substring match would be an oracle for file locations. |
| E5 | Solr leakage | `before_dataset_index` drops `res_url`; chained `package_search` whitelists `fl` and `facet.field` (`rewi.access.search_extra_fields`) | No URL harvesting through search |
| E6 | DataStore | Chained `datastore_search` / `datastore_search_sql` auth ANDed with E3; `_table_metadata` denied; `ckan.datastore.sqlsearch.enabled = false` | Covers the API, `/datastore/dump/<id>` and DataTables AJAX |
| E7 | Validation reports (contain cell values) | Chained `resource_validation_show` and `rewi_package_validation_show` auth ANDed with E3 | |
| E8 | Previews | `ckan.views.default_views = datatables_view`; `package/resource_read.html` hides views unless `h.rewi_can_download(res.id)` | Anonymous users never see previews |
| E9 | Upload only by org editors and admins (R19) | `ckan.auth.create_unowned_dataset`, `create_dataset_if_not_in_organization`, `anon_create_dataset`, `user_create_organizations` = false | `package_create` needs `create_dataset` on some org |
| E10 | Tier desync | Chained `bulk_update_public` / `bulk_update_private` auth → deny | Tier changes only through validators |
| E11 | Side doors | `allow_dataset_collaborators`, `reveal_private_datasets`, `public_activity_stream_detail`, `public_user_details`, `user_create_groups` = false; activity redaction (`access/activity.py`) | See below |
| E12 | CSRF | `ckan.csrf_protection.ignore_extensions = false`; `{{ h.csrf_input() }}` in every REWI form | |
| E13 | Gated tiers need uploads | Validator `rewi_require_upload_for_restricted` | META-ONLY and PRIVATE resources must have `url_type == 'upload'`. A sysadmin may set `context['rewi_allow_links']`. |
| E14 | Warehouse | Roles and `FORCE ROW LEVEL SECURITY`; marts filter by tier and aggregate use | Apps read aggregates only |
| E15 | DCAT | Inherits E4/E5; META-ONLY distributions get `dcat:accessURL` = the request page and no `downloadURL`; private datasets are never emitted | |
| E16 | Apps | Caddy `forward_auth` → `/rewi/app-auth/<slug>` enforces the registry `audience`; client `X-Rewi-*` headers stripped | See [Apps](apps.md) |

**Activity snapshots (E11).** CKAN 2.11's activity list actions
(`package_activity_list`, `organization_activity_list`,
`recently_changed_packages_activity_list` and `activity_show`) return full
dataset snapshots, including exact geometry and resource URLs, to anyone
who can see the dataset, even with `public_activity_stream_detail = false`.
That setting only guards the `include_data` auth path. `access/activity.py`
therefore shrinks each snapshot to a **title-only stub** (id, name, title,
type, owner_org, private, state) for everyone except sysadmins and members
of the owning organization, and refuses `activity_data_show` and
`activity_diff` to them. When a dataset becomes PRIVATE, its earlier
activities are relabelled `member-<org_id>` synchronously, and nightly by
`ckan rewi-access reconcile-activity`.

**Flat organizations (R28).** Chained `organization_create` and
`organization_update` in `access/actions.py` reject a non-empty `groups`.
A chained `member_create` auth denies `object_type == 'group'` into an
organization, and `ckan.auth.roles_that_cascade_to_sub_groups` is empty.

## The download hook, step by step

```mermaid
--8<-- "docs/diagrams/download-hook-sequence.mmd"
```

The decision itself is pure Python (`access/policy.py`). It is unit-tested
against the full tier × relation matrix, and `tests/e2e/test_tier_matrix.py`
checks it end to end on every channel against `tests/e2e/expected_matrix.yaml`.

## Validation and promotion hooks

```mermaid
--8<-- "docs/diagrams/pipeline-sequence.mmd"
```

| Step | Hook | Where |
|---|---|---|
| Resolve `validation_template` to `schema` and `rewi_resource_role` | `IResourceController.before_resource_create/update` → `_apply_template` | `ext/plugin.py` |
| Choose sync or async | `IDataValidation.set_create_mode` / `set_update_mode` (file size vs `sync_validation_max_bytes`) | `ext/plugin.py` |
| Keep unvalidated files out of tables | `IXloader.can_upload` → False; `IDataValidation.can_validate` → False | `ext/plugin.py` |
| Fingerprint and enqueue package validation | `after_dataset_create/update`, resource after-hooks | `ext/packages/fingerprint.py`, `ext/packages/jobs.py` |
| Package validation | `validate_package(package_id, fingerprint)`, queue `evidence` | `ext/packages/jobs.py`, `ext/packages/validation.py` |
| Promotion | `IRewiPackageValidation.after_package_validation` → `promote_package` | `ext/warehouse/plugin.py`, `ext/warehouse/jobs.py`, `ext/warehouse/loader.py` |
| Retraction | `after_dataset_delete` → `retract_package` | `ext/warehouse/plugin.py` |
| Catalog mirror (every dataset, synchronous on tier and aggregate-use changes) | `after_dataset_create/update` | `ext/warehouse/catalog.py` |

## Actions

| Plugin | Actions (`/api/3/action/<name>`) |
|---|---|
| `rewi_schemas` | `rewi_package_type_list`, `rewi_package_type_show`, `rewi_package_import`, `rewi_package_validation_show` |
| `rewi_access` | `rewi_access_request_create`, `_list`, `_show`, `_decide`, `_withdraw`; `rewi_access_grant_list`, `rewi_access_grant_revoke`; `rewi_membership_request_create`, `_list`, `_decide`, `_withdraw`; `rewi_download_stats`; `rewi_governance_show` |
| `rewi_research` | `rewi_search`, `rewi_project_summary`, `rewi_paper_from_doi` |
| `rewi_insights` | `rewi_stats_public`, `rewi_stats_coverage`, `rewi_stats_registered`, `rewi_stats_project_effort`, `rewi_org_dashboard` |
| `rewi_warehouse` | `rewi_warehouse_load_list`, `rewi_facility_autocomplete`, `rewi_facility_dossier` |
| `rewi_dcat` | `rewi_crosswalk_show`, `rewi_external_identifier_upsert` |

## Command-line interface

| Group | Commands |
|---|---|
| `ckan rewi-types` | `list`, `reload`, `validate-examples [KEY ...]` |
| `ckan rewi-access` | `expire`, `reconcile-activity` |
| `ckan rewi-papers` | `import --csv FILE --org ORG [--dry-run] [--skip-invalid]` |
| `ckan rewi-warehouse` | `upgrade`, `downgrade`, `status`, `load-boundaries`, `seed-facilities`, `rebuild`, `sync-catalog`, `prune-archive`, `promote` |
| `ckan rewi-dcat` | `crosswalk-doc OUTPUT [--check]`, `add-source URL TITLE [--type] [--frequency] [--rdf-format]` |
| `ckan rewi-insights` | `refresh-marts [--recreate \| --if-stale]`, `status`, `render-sql` |
| `ckan rewi-theme` | `ensure-pages [--overwrite]` |
| `ckan rewi-seed` | `demo [--reset] [--no-warehouse] [--no-boundaries]`, `tokens [--output] [--name]`, `plan` |
