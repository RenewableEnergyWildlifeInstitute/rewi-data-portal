# Plugins and hooks

All of the portal's CKAN code is in one distribution,
`ckanext-rewi_schemas`, whose `setup.py` declares nine plugins and one RDF
profile. This page lists them, the contracts they share, and the
enforcement points that keep data in its tier. `ext/` stands for
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/`.

## Plugin inventory

Class paths are relative to the `ckanext.rewi_schemas` package.

| Plugin | Class | CKAN interfaces | Purpose |
|---|---|---|---|
| `rewi_theme` | `theme.plugin:RewiThemePlugin` | IConfigurer, IConfigDeclaration, ITemplateHelpers, IBlueprint | REWI styling, header, footer, the home page's About and FAQ, and redirects from the retired `/pages/` addresses ([R7](../requirements.md#r7 "rewi.org styling")) |
| `rewi_access` | `access.plugin:RewiAccessPlugin` | IConfigurer, IConfigDeclaration, IValidators, IAuthFunctions, IActions, IPackageController, IMiddleware, ISignal, IClick, IBlueprint, ITemplateHelpers | Tiers, the download gate, access and membership requests, grants, flat organizations, audit, the governance tab |
| `rewi_research` | `research.plugin:RewiResearchPlugin` | IConfigurer, IConfigDeclaration, ITemplateHelpers, IValidators, IActions, IAuthFunctions, IBlueprint, IClick, IPackageController | Projects and papers ([R5](../requirements.md#r5 "Research projects as the primary unit")), `/search` ([R16](../requirements.md#r16 "One search for datasets, projects and papers")), Crossref, `rewi-papers import` |
| `rewi_insights` | `insights.plugin:RewiInsightsPlugin` | IConfigurer, IConfigDeclaration, IActions, IAuthFunctions, IBlueprint, IClick, ITemplateHelpers, IRewiInsight | Marts, `/insights` pages, the organization dashboard ([R15](../requirements.md#r15 "US coverage maps"), [R23](../requirements.md#r23 "Organization dashboard") to [R25](../requirements.md#r25 "Dashboards and a simulation app for signed-in users")) |
| `rewi_apps` | `apps.plugin:RewiAppsPlugin` | IConfigurer, IConfigDeclaration, IBlueprint, ITemplateHelpers | The `/apps` gallery, `/rewi/app-auth/<slug>` ([R29](../requirements.md#r29 "Room for new visualizations and apps")) |
| `rewi_dcat` | `dcat.plugin:RewiDcatPlugin` | IConfigurable, IConfigDeclaration, IActions, IAuthFunctions, IClick, IDCATRDFHarvester, IDCATURIGenerator | Harvest hooks, crosswalk actions ([R14](../requirements.md#r14 "DCAT harvesting and crosswalk")) |
| `rewi_warehouse` | `warehouse.plugin:RewiWarehousePlugin` | IConfigurer, IConfigDeclaration, IPackageController, IActions, IAuthFunctions, IBlueprint, IClick, IRewiPackageValidation | Catalog mirror, promotion, facility dossier ([R3](../requirements.md#r3 "A database for CKAN and a cumulative database"), [R10](../requirements.md#r10 "Unvalidated data stay as files")) |
| `rewi_schemas` | `plugin:RewiSchemasPlugin` | IConfigurer, IConfigurable, IConfigDeclaration, ITemplateHelpers, IValidators, IActions, IAuthFunctions, IBlueprint, IClick, IResourceController, IPackageController, IDataValidation, IXloader | Package types, template resolution, sync and async validation, package validation ([R8](../requirements.md#r8 "New package types, and data that is not a package") to [R11](../requirements.md#r11 "Validate on upload and change"), [R13](../requirements.md#r13 "More package types later"), [R32](../requirements.md#r32 "Frictionless data packages, not Trapper")) |
| `rewi_seed` | `seed.plugin:RewiSeedPlugin` | IClick, IConfigDeclaration | Demo data, for dev and staging only |
| `rewi_dcat` RDF profile | `dcat.profiles:RewiDCATProfile`, entry point group `ckan.rdf.profiles` | ckanext-dcat `RDFProfile` | The REWI crosswalk, applied after `dcat_us_3` |

### Plugin order

For IConfigurer and templates, the plugin listed first in `ckan.plugins`
wins. `rewi_theme` is first, so its templates override everyone's.
`rewi_schemas` comes before `validation`, so that its resource-form and
schema handling run first:

```text
ckan.plugins = rewi_theme rewi_access rewi_research rewi_insights rewi_apps rewi_dcat
               rewi_warehouse rewi_schemas
               scheming_datasets validation activity datastore xloader datatables_view
               harvest dcat dcat_rdf_harvester dcat_json_harvester structured_data
               spatial_metadata spatial_query pages tracking image_view text_view
```

The list is in `ckan/config/ckan.ini.d/00-base.ini`, and `ckan/Dockerfile`
repeats it in `CKAN__PLUGINS`. The image build fails if the two differ, so
a new plugin goes in both.

### REWI interfaces

| Interface | Module | Methods | Described in |
|---|---|---|---|
| `IRewiPackageType` | `ext/interfaces.py` | `rewi_package_type_paths() -> list[str]`, `rewi_package_checks() -> dict[str, factory]` | [Package types](package-types.md#plugin-interfaces) |
| `IRewiPackageValidation` | `ext/interfaces.py` | `after_package_validation(package_id, status, fingerprint, report)` | [Package types](package-types.md#plugin-interfaces) |
| `IRewiInsight` | `ext/apps/interfaces.py` | `rewi_insights() -> list[dict]` | [Apps](apps.md#insight-pages) |

## Shared contracts

### Internal writes

Pipeline writes pass `context['rewi_internal'] = True`, built by
`internal_context()` in `ext/packages/jobs.py`. The fingerprint and
promotion hooks ignore them, which stops the package-validation job from
re-triggering itself. `can_validate` also returns false for them, so the
files are not validated again.

Only an internal write may set pipeline-owned fields, such as
`rewi_package_validation_status`, so a form or an API call cannot forge a
verdict.

### Job queues

| Queue | Worker | Jobs |
|---|---|---|
| `default` | `ckan-worker` | Resource validation, xloader, mail |
| `evidence` | `ckan-worker-evidence` | Package validation (`rewi-validate-<id>`), promotion (`rewi-promote-<id>`), retraction (`rewi-retract-<id>`), mart refresh (`rewi-marts`) |

### Audit log

`ckanext.rewi_schemas.access.audit.write_audit(actor_id, action,
object_type, object_id, org_id, detail)` writes a `rewi_audit` row. Call
it for anything that core activity does not record.

### Migrations

CKAN-database tables use alembic under `ext/migration/rewi_schemas/` and
`ext/migration/rewi_access/`, applied by `ckan db upgrade -p <plugin>`.
CKAN 2.11 looks there because it trims the plugin class's directory back
to the first package under `ckanext/`, and appends `migration/<plugin>/`.
Warehouse DDL is separate: the revisions in `ext/warehouse/alembic/`
apply it, through `ckan rewi-warehouse upgrade`.

## Enforcement points

Each enforcement point keeps file contents or locations from anyone who
may not download them, and most apply the rule of E3. The design is in
the architecture's
[Enforcement points](../architecture.md#64-enforcement-points) section.

| Point | Protects | Hook or setting | Rule |
|---|---|---|---|
| E1 | Metadata visibility | Core `DefaultPermissionLabels`, driven by `private`, which `rewi_tier_to_private` sets | Public and Restricted Access metadata is public ([R2](../requirements.md#r2 "Metadata open to all, downloads for signed-in users")). Private metadata is visible to the organization only. |
| E2 | File and redirect downloads | `IMiddleware.make_middleware` wraps every view function that is `ckan.views.resource.download`: `resource.download`, `dataset_resource.download`, `project_resource.download`, `paper_resource.download` | Anonymous: redirect to `/user/login?came_from=`. Denied: 403. Success: a `rewi_download_event`. |
| E3 | The auth function `rewi_resource_download` | `IAuthFunctions`, not allowed for anonymous users | The package comes from the `Resource` row. Sysadmins and any org role: allow. Public: logged in. Restricted Access: active grant. Private: deny. |
| E4 | Resource URLs | `IPackageController.after_dataset_show`, skipped under `ignore_auth`. Chained `package_search`, `resource_search` and `current_package_list_with_resources` in `access/redaction.py`. | `resource.url` becomes the gated `/download` URL whenever E3 would deny. `resource_search` refuses `url:` queries from non-sysadmins, because a substring match would reveal file locations. |
| E5 | The search index | `before_dataset_index` drops `res_url`. Chained `package_search` allows only listed `fl` and `facet.field` values, plus `rewi.access.search_extra_fields`. | No URL harvesting through search. |
| E6 | The DataStore | Chained `datastore_search` and `datastore_search_sql` auth, ANDed with E3. `_table_metadata` denied. `ckan.datastore.sqlsearch.enabled = false`. | Covers the API, `/datastore/dump/<id>` and DataTables AJAX. |
| E7 | Validation reports, which contain cell values | Chained `resource_validation_show` and `rewi_package_validation_show` auth, ANDed with E3 | Only users who may download see reports. |
| E8 | Previews | `ckan.views.default_views = datatables_view`. `package/resource_read.html` hides views unless `h.rewi_can_download(res.id)`. | Only users who may download see previews. |
| E9 | Uploads ([R19](../requirements.md#r19 "Only organization members upload")) | `ckan.auth.create_unowned_dataset`, `create_dataset_if_not_in_organization`, `anon_create_dataset`, `user_create_organizations` = false | `package_create` needs `create_dataset` on an organization. |
| E10 | Tier consistency | Chained `bulk_update_public` and `bulk_update_private` auth deny | The tier changes only through validators. |
| E11 | Side doors | `allow_dataset_collaborators`, `reveal_private_datasets`, `public_activity_stream_detail`, `public_user_details`, `user_create_groups` = false. Activity redaction in `access/activity.py`. | See [Activity snapshots](#activity-snapshots). |
| E12 | CSRF | `ckan.csrf_protection.ignore_extensions = false`. `{{ h.csrf_input() }}` in every REWI form. | REWI forms are protected like core forms. |
| E13 | Uploads in gated tiers | Validator `rewi_require_upload_for_restricted` | Restricted Access and Private resources must have `url_type == 'upload'`. A sysadmin may set `context['rewi_allow_links']`. |
| E14 | The Warehouse | Roles and `FORCE ROW LEVEL SECURITY`. Only contributed data that are not under embargo are loaded, and marts filter by tier. | Apps read aggregates only. |
| E15 | DCAT | The `rewi_dcat` profile, which inherits E4 and E5 | Restricted Access distributions get `dcat:accessURL` set to the request page, and no `downloadURL`. Private datasets are never emitted. |
| E16 | Apps | Caddy's `forward_auth` asks `/rewi/app-auth/<slug>`, which enforces the registry `audience`. Client `X-Rewi-*` headers are stripped. | See [Apps](apps.md#how-a-request-is-authenticated). |
| E17 | Study areas | Validator `rewi_generalize_spatial` (`geo.clean`, `geo.generalize_with_places`); `redact_package` strips `rewi_spatial_exact` unless `PackageAccess.sees_exact`; `access/activity.py` drops old snapshots' `spatial` for outsiders; `access/study_area.py` builds page maps from redacted dicts only. | Members, sysadmins and active grantees see the exact shape; everyone else a box per state. See [architecture 6.6](../architecture.md#66-location-privacy). |
| E18 | Dataset comments | `access/comments.py` chains every ckanext-comments auth function | Threads only on datasets; Private threads are NotFound to non-members. |
| E19 | Hidden organizations and governance activities | `access/hidden_orgs.py` (chained org show/list/autocomplete and auth), `access/org_activity.py` with the filter in `access/activity.py`, `research/join.py` | Hidden orgs are NotFound to non-members; Member Added / Access Granted / Access Denied are for the org's members and sysadmins only. |

### Activity snapshots

CKAN 2.11's activity actions `package_activity_list`,
`organization_activity_list`, `recently_changed_packages_activity_list`
and `activity_show` return full dataset snapshots, including exact
geometry and resource URLs, to anyone who can see the dataset. This
happens even with `public_activity_stream_detail = false`, which guards
only the `include_data` auth path.

`access/activity.py` therefore shrinks each snapshot to a stub for
everyone except sysadmins and members of the owning organization. The
stub keeps `id`, `name`, `title`, `type`, `owner_org`, `private` and
`state`. The same users are refused `activity_data_show` and
`activity_diff`. When a dataset becomes Private, its earlier activities
are relabelled `member-<org_id>` at once, and again nightly by
`ckan rewi-access reconcile-activity`.

### Flat organizations

Organizations are flat ([R28](../requirements.md#r28 "Flat organizations")). Chained `organization_create` and
`organization_update` in `access/actions.py` reject a non-empty `groups`.
A chained `member_create` auth denies `object_type == 'group'` into an
organization, and `ckan.auth.roles_that_cascade_to_sub_groups` is empty.

## The download hook

The `rewi_access` middleware (E2) calls `rewi_resource_download` (E3)
before the core download view runs:

```mermaid
--8<-- "docs/diagrams/download-hook-sequence.mmd"
```

The rule is in `access/policy.py`. `ext/tests/access/test_matrix.py`
checks it for every kind of user, tier and channel, and
`tests/e2e/test_tier_matrix.py` checks it end to end against
`tests/e2e/expected_matrix.yaml`.

## Validation and promotion hooks

An upload is validated file by file, then as a package, and a valid
package is promoted into the Warehouse:

```mermaid
--8<-- "docs/diagrams/pipeline-sequence.mmd"
```

| Step | Hook | Module |
|---|---|---|
| Give ckanext-validation the dataset's id as `package_id` (the form sends the name from the URL, and the fork's lock against re-validating in `after_dataset_update` is keyed by id), and guess an empty `format` from the uploaded file's name, so a new upload is validated before it is stored | `IResourceController.before_resource_create` and `before_resource_update`, through `_prepare_for_validation` | `ext/plugin.py` |
| Resolve `validation_template` to `schema` and `rewi_resource_role` | `IResourceController.before_resource_create` and `before_resource_update`, through `_apply_template` | `ext/plugin.py` |
| Choose sync or async, by file size against `sync_validation_max_bytes` | `IDataValidation.set_create_mode` and `set_update_mode` | `ext/plugin.py` |
| Explain a rejected upload on the form in plain language: problems with the file, then the heading row, then values grouped by column, with knock-on errors dropped. ckanext-validation's own override of `scheming/snippets/errors.html` never renders, because `scheming_datasets` comes first, so its report used to show as a raw dict | `scheming/snippets/errors.html` calls `h.rewi_validation_error_summary`, rendered by `rewi/snippets/validation_problems.html` | `ext/helpers.py`, `ext/packages/report_messages.py` |
| Keep unvalidated files out of tables | `IXloader.can_upload` and `IDataValidation.can_validate` return false | `ext/plugin.py` |
| Fingerprint, and enqueue package validation | `after_dataset_create`, `after_dataset_update`, the resource after-hooks | `ext/packages/fingerprint.py`, `ext/packages/jobs.py` |
| Validate the package | `validate_package(package_id, fingerprint)`, queue `evidence` | `ext/packages/jobs.py`, `ext/packages/validation.py` |
| Promote | `IRewiPackageValidation.after_package_validation` enqueues `promote_package` | `ext/warehouse/plugin.py`, `ext/warehouse/jobs.py`, `ext/warehouse/loader.py` |
| Retract | `after_dataset_delete` enqueues `retract_package` | `ext/warehouse/plugin.py` |
| Mirror every dataset into `catalog`, synchronously when the tier, contribution or embargo changes | `after_dataset_create`, `after_dataset_update` | `ext/warehouse/catalog.py` |

## Actions

All actions are at `/api/3/action/<name>`.

| Plugin | Actions |
|---|---|
| `rewi_schemas` | `rewi_package_type_list`, `rewi_package_type_show`, `rewi_package_import`, `rewi_package_validation_show` |
| `rewi_access` | `rewi_access_request_create`, `rewi_access_request_list`, `rewi_access_request_show`, `rewi_access_request_decide`, `rewi_access_request_withdraw`, `rewi_access_grant_list`, `rewi_access_grant_revoke`, `rewi_membership_request_create`, `rewi_membership_request_list`, `rewi_membership_request_decide`, `rewi_membership_request_withdraw`, `rewi_download_stats`, `rewi_governance_show` |
| `rewi_research` | `rewi_search`, `rewi_project_summary`, `rewi_paper_from_doi` |
| `rewi_insights` | `rewi_stats_public`, `rewi_stats_coverage`, `rewi_stats_registered`, `rewi_stats_project_effort`, `rewi_org_dashboard` |
| `rewi_warehouse` | `rewi_warehouse_load_list`, `rewi_facility_autocomplete`, `rewi_facility_dossier` |
| `rewi_dcat` | `rewi_crosswalk_show`, `rewi_external_identifier_upsert` |

## Command-line interface

| Group | Commands |
|---|---|
| `ckan rewi-types` | `list`, `reload`, `validate-examples [KEY ...]` |
| `ckan rewi-access` | `expire`, `lift-embargoes`, `reconcile-activity`, `reclean-spatial [--dry-run]`, `verify-user NAME` |
| `ckan rewi-research` | `reindex-projects`, `sever-private-links [--dry-run]` |
| `ckan rewi-doi` | `sync`, `status` |
| `ckan rewi-papers` | `import --csv FILE --org ORG [--dry-run] [--skip-invalid]` |
| `ckan rewi-warehouse` | `upgrade`, `downgrade`, `status`, `load-boundaries`, `seed-facilities`, `rebuild`, `sync-catalog`, `prune-archive`, `promote`, `analyst-logins sync`, `analyst-logins list` |
| `ckan rewi-dcat` | `crosswalk-doc OUTPUT [--check]`, `add-source URL TITLE [--type] [--frequency] [--rdf-format]` |
| `ckan rewi-insights` | `refresh-marts [--recreate \| --if-stale]`, `status`, `render-sql` |
| `ckan rewi-seed` | `demo [--reset] [--no-warehouse] [--no-boundaries]`, `tokens [--output] [--name]`, `plan` |
