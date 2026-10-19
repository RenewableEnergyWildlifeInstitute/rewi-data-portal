# Developers

This section is for people who change the portal's code: CKAN plugins,
package types, apps, the Warehouse or these docs.

Start with the [architecture](../architecture.md). It is the authoritative
design, and every component in the build plan points back to its sections.
The pages here are the practical companion:

| Page | Covers |
|---|---|
| [Repository map](repo-map.md) | Where everything lives |
| [Plugins and hooks](plugins-and-hooks.md) | The nine `rewi_*` plugins, their CKAN interfaces, and enforcement points E1–E16 |
| [Package types](package-types.md) | The manifest contract, and a tutorial adding `bat_acoustic_v1` |
| [Built-in package types](package-types/index.md) | Generated pages for every shipped type |
| [Apps](apps.md) | The app registry, `forward_auth` and the app contract |
| [DCAT crosswalk](dcat-crosswalk.md) | REWI ↔ DCAT-US 3 ↔ DCAT-AP 3 ↔ schema.org (generated) |
| [Warehouse schema](warehouse-schema.md) | `rewi_evidence` schemas, ERDs, roles |
| [Testing](testing.md) | Unit, CKAN, R and end-to-end tests; demo data |
| [Documentation](docs.md) | Building this site; diagrams, screenshots and the ERD |

## Ground rules

1. **Extend, do not fork.** Every plugin lives in the one distribution
   `ckan/extensions/ckanext-rewi_schemas`, beside the original
   `rewi_schemas` plugin, so its history and entry point are kept.
2. **New package types and apps go in registries and data folders**, never
   in core code (R8, R13, R29).
3. **CKAN is the system of record.** The Warehouse is derived, and can
   always be rebuilt from CKAN and the input archive.
4. **Every download channel goes through one auth function**,
   `rewi_resource_download`. If you add a way to reach data, gate it there
   and add it to the end-to-end tier matrix.
5. **Internal patches set `context['rewi_internal'] = True`** so that the
   fingerprint and promotion hooks do not fire again.

## The system at a glance

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

```mermaid
--8<-- "docs/diagrams/pipeline-sequence.mmd"
```
