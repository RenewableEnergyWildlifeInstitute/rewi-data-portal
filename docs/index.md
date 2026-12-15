# REWI Wildlife Data Portal

The REWI Wildlife Data Portal is where researchers, energy companies and
agencies publish, find and reuse wildlife data from renewable-energy sites.
The portal is built on [CKAN](https://ckan.org) 2.11. It checks each upload
against a [Frictionless Data Package](https://datapackage.org) schema, and
loads validated data into the REWI Wildlife Evidence Warehouse. The
Warehouse is a shared database that links camera-trap observations,
movement tracks, survey effort, facility characteristics, operations
schedules and papers by facility.

This documentation has one section for each kind of reader:

<div class="grid cards" markdown>

- **[Users](user/index.md)**

    Create an account and search datasets, projects and papers. Understand
    the three access tiers, request Restricted Access data and upload a data
    package. Use the dashboards and the solar camera-trap simulator.

- **[Organization Administrators and Data Managers](admin/index.md)**

    Manage members and roles, decide access requests, read your
    organization's dashboard, choose tiers, contribution and embargoes, and resolve
    facility codes.

- **[Maintainers](maintainer/index.md)**

    Install and configure the Docker Compose stack, and back it up and
    restore it. Upgrade CKAN, run harvesters, look after the Warehouse, and
    monitor the service within its hosting budget.

- **[Developers](developer/index.md)**

    Find your way around the repository and the CKAN plugins. Add a package
    type or an app, and run the tests.

</div>

## Portal components

The first diagram shows how the portal serves a request; the second shows
the work done in the background. The [architecture](architecture.md) explains the design behind
them. The client's numbered requirements are listed in
[Requirements](requirements.md).

```mermaid
--8<-- "docs/diagrams/component.mmd"
```

Background work runs outside the web requests, in workers fed by job queues:

```mermaid
--8<-- "docs/diagrams/component-jobs.mmd"
```

Each service that reads or writes the Wildlife Evidence Warehouse connects
with its own database role, which limits what it can see:

```mermaid
--8<-- "docs/diagrams/warehouse-roles.mmd"
```

## Access tiers

Every dataset has one of three *access tiers*. The tier decides who can
find the dataset and who can download its files:

| Tier | Who can find it | Who can download the files |
|---|---|---|
| Public | Everyone, without logging in | Every logged-in user, under CC BY-SA 4.0 |
| Restricted Access (owner-managed) | Everyone, without logging in | The owning organization, users it grants time-limited access, and the listed members of the dataset's research project |
| Private (hidden) | The owning organization and sysadmins | The owning organization |

Each tier has exactly one licence, set from the tier. Downloading a file
always requires logging in. [Access tiers](user/tiers.md) describes the
tiers in full and helps you choose one.

Two more choices go with the tier:

- **Contribute to the Evidence Warehouse.** Public data are always
  contributed; Restricted Access and Private data only if their owner
  chooses, at any time, after confirming that they have the permissions
  and data sharing agreements to do so. Only contributed data are loaded
  into the Warehouse and count towards the pooled statistics and the
  simulation model. Contributing does not change who can download the files.
- **Embargo.** An owner can hold a dataset back until a date: until then
  its files are not open to everyone its tier would allow, and its data
  are not loaded into the Warehouse. Project members and people the owner
  grants access can still download them.

Datasets in research projects, or listed by papers, must be Public or
Restricted Access, and projects are never Private. Researchers outside REWI
can apply for time-limited access to contributed Warehouse data; REWI
decides, and the contributing organizations are notified.

## Client decisions

The rules above follow these client decisions:

- 2026-12-08: a "study", in the rule that a number is shown only when it
  combines at least 5 studies from 3 owners, is a research project. A
  dataset that belongs to no project is a study of its own.
- 2026-12-11: each tier has exactly one licence. Public data use
  CC BY-SA 4.0; CC BY 4.0 and CC0 are no longer offered for datasets.
  Papers and harvested records keep the licence of their source.
- 2026-12-14: contributing to the Evidence Warehouse is a choice separate
  from the licence and open to every tier; owners can embargo a dataset;
  REWI may give outside researchers Warehouse access; Private datasets
  cannot join research projects, and Private is described as hidden from
  other users, not from REWI's administrators.
- 2026-12-15: turning contribution on needs the consent statement, and an
  embargo's reason is optional.

The details are in the architecture, under
[Evidence Warehouse contribution and embargo](architecture.md#67-evidence-warehouse-contribution-and-embargo),
and each requirement on [Requirements](requirements.md) lists the
decisions that changed it.

One behaviour is still provisional, and may change when the client decides:

- REWI's existing library of papers is not imported in bulk. A sysadmin can
  import it when REWI decides to.

The questions are listed in the architecture, under
[Risks and open questions](architecture.md#15-risks-and-open-questions).
