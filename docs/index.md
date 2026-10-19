# REWI Wildlife Data Portal

The REWI Wildlife Data Portal is where researchers, energy companies and
agencies publish, find and reuse wildlife data from renewable-energy sites.
It is built on [CKAN](https://ckan.org) 2.11 and validates uploads against
[Frictionless Data Package](https://datapackage.org) schemas. Validated data
is loaded into the **REWI Wildlife Evidence Warehouse**, a shared database
that links camera-trap observations, movement tracks, survey effort,
facility characteristics, operations schedules and papers by facility.

This site has a section for each kind of reader.

<div class="grid cards" markdown>

- **[Users](user/index.md)**

    Sign up, search across datasets, projects and papers, understand the
    three access tiers, request META-ONLY data, upload a data package and
    use the dashboards and the solar camera-trap simulator.

- **[Organization Administrators and Data Managers](admin/index.md)**

    Manage members and roles, decide access requests, read your
    organization's dashboard, choose tiers and aggregate use, and resolve
    facility keys.

- **[Maintainers](maintainer/index.md)**

    Install and configure the Docker Compose stack, back it up and restore
    it, upgrade CKAN, run harvesters, look after the Evidence Warehouse and
    monitor the service within its hosting budget.

- **[Developers](developer/index.md)**

    Find your way around the repository, the CKAN plugins and their
    enforcement points. Add a data-package type or an app, and run the tests.

</div>

## How the portal fits together

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

The design behind this site is in the [architecture](architecture.md), and
the client's numbered requirements (R1 to R32) are in
[requirements](requirements.md). Pages cite requirement numbers, such as
*R21*, wherever a behaviour exists because of one.

## Three sharing terms

Every dataset has one of three **access tiers** (R1, R21):

| Tier | Who can find it | Who can download the files |
|---|---|---|
| **PUBLIC** | Everyone, without logging in | Every registered user, under CC BY 4.0 |
| **META-ONLY** | Everyone, without logging in | The owning organization, plus users the owner grants time-limited access |
| **PRIVATE** | Only the owning organization and sysadmins | The owning organization |

Downloading always needs an account (R2). The [tiers page](user/tiers.md)
helps you choose a tier.

!!! note "Client decisions still open"
    Four defaults are provisional until the client confirms them
    (architecture.md 15). Each one is a configuration setting:

    - "CC-A" is read as **CC BY 4.0** (`rewi.access.public_license_id = cc-by`).
    - A "study" in the five-studies, three-owners rule is a **research project**, or the dataset when it has none.
    - META-ONLY and PRIVATE data feed aggregates and the simulation model **only if the owner opts in** (`rewi_allow_aggregate_use`, default off).
    - REWI's existing paper library is **not bulk-imported** in v1. `ckan rewi-papers import` is available when REWI decides to import it.
