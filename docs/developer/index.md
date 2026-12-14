# Developers

This section is for people who change the portal's code: CKAN plugins,
package types, apps, the Warehouse or these docs. The
[architecture](../architecture.md) is the authoritative design. These
pages describe the code, and link to the architecture for the reasons
behind it.

| Page | Covers |
|---|---|
| [Repository map](repo-map.md) | Where everything lives |
| [Plugins and hooks](plugins-and-hooks.md) | The nine `rewi_*` plugins, their CKAN interfaces, and enforcement points E1 to E19 |
| [Package types](package-types.md) | The manifest contract, and a tutorial adding `bat_acoustic_v1` |
| [Built-in package types](package-types/built-in.md) | Generated pages for every shipped type |
| [Example: bat_acoustic_v1](examples/bat_acoustic_v1/README.md) | The tutorial's type, as uploaders see it |
| [Apps](apps.md) | The app registry, `forward_auth` and the app contract |
| [DCAT crosswalk](dcat-crosswalk.md) | REWI to DCAT-US 3, DCAT-AP 3 and schema.org, generated |
| [Warehouse schema](warehouse-schema.md) | `rewi_evidence` schemas and ERDs |
| [Study area maps plan](study-area-plan.md) | The in-progress build plan for study areas and their maps |
| [Testing](testing.md) | The test suites, demo data and the tier matrix |
| [Documentation](docs.md) | Building this site, figures, and the writing style |

## Ground rules

Five rules apply to every change:

- Extend, do not fork. Every plugin lives in the one distribution
  `ckan/extensions/ckanext-rewi_schemas`, beside the original
  `rewi_schemas` plugin, so its history and entry points are kept.
- New package types and apps go in registries and data directories, never
  in core code ([R8](../requirements.md#r8 "New package types, and data that is not a package"), [R13](../requirements.md#r13 "More package types later"), [R29](../requirements.md#r29 "Room for new visualizations and apps")).
- CKAN is the system of record. The Warehouse is derived, and can always
  be rebuilt from CKAN and the input archive.
- Every download channel goes through one auth function,
  `rewi_resource_download`. If you add a way to reach data, gate it there
  and [add it to the tier matrix](testing.md#adding-a-test-for-a-new-download-channel).
- Pipeline writes set `context['rewi_internal'] = True`, so that the
  fingerprint and promotion hooks do not fire again. See
  [Internal writes](plugins-and-hooks.md#internal-writes).

## The system at a glance

The first diagram shows how a request is served:

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

The second shows the background work:

```mermaid
--8<-- "docs/diagrams/component-jobs.mmd"
```

The third shows the Warehouse role each service connects as:

```mermaid
--8<-- "docs/diagrams/warehouse-roles.mmd"
```

The fourth shows how an upload is validated and promoted.
[Validation and promotion hooks](plugins-and-hooks.md#validation-and-promotion-hooks)
lists the hook behind each step.

```mermaid
--8<-- "docs/diagrams/pipeline-sequence.mmd"
```
