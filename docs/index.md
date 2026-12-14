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
    organization's dashboard, choose tiers and aggregate use, and resolve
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
| Restricted Access (owner-managed) | Everyone, without logging in | The owning organization, and users it grants time-limited access |
| Private (hidden) | The owning organization and sysadmins | The owning organization |

Each tier has exactly one licence, set from the tier. Public data always
count towards the pooled statistics and the simulation model, Restricted Access
data only if their owner opts in, and Private data never.
Downloading a file always requires logging in. [Access tiers](user/tiers.md)
describes the tiers in full and helps you choose one.

## Client decisions

The client decided on 2026-12-14 to separate the licence from pooling. These
changes are still being built; until they are released the portal follows
the decisions of 2026-12-11 below.

- Contributing a dataset to the Evidence Warehouse is a choice separate
  from its licence, open to every tier. Public data are always contributed;
  Restricted Access and Private data only if their owner chooses, at any
  time. Only contributed data are loaded into the Warehouse, so REWI
  analysts see contributed data only.
- REWI may give outside researchers access to Warehouse data after they
  apply and REWI approves; the contributing organizations are notified.
- Owners can embargo a dataset until a date, holding back both downloads
  and contribution.
- Private datasets cannot join research projects, and Private is described
  as hidden from other users, not from REWI's administrators.

The details are in the architecture, under
[Evidence Warehouse contribution and embargo](architecture.md#67-evidence-warehouse-contribution-and-embargo).

The client decided on 2026-12-11 that each tier has exactly one licence,
and that pooling follows the licence:

- Public data use CC BY-SA 4.0 and always contribute to the pooled
  statistics and the simulation model. CC BY 4.0 and CC0 are no longer
  offered for datasets.
- Restricted Access (owner-managed) data use the licence "Owner-managed – files
  shared by owner grant", and contribute only if their owner opts in.
- Private (hidden) data use the licence "Hidden – not shared outside the
  organization", and never contribute. To pool them, choose Restricted
  Access and opt in. *Superseded 2026-12-14: contribution is a separate
  choice, and the licence is retitled "Private – files kept within the
  organization (portal operators can access them)".*

Papers and harvested records keep the licence of their source.

The client confirmed three behaviours on 2026-12-08. The first and the
third were superseded on 2026-12-11:

- Every Public dataset uses CC BY 4.0 or CC0. CC BY 4.0, the licence that
  the requirements call "CC-A", is the default. *Superseded: Public data
  use CC BY-SA 4.0.*
- A "study", in the rule that a number is shown only when it combines at
  least 5 studies from 3 owners, is a research project. A dataset that
  belongs to no project is a study of its own.
- Restricted Access and Private data contribute to aggregate statistics and to the
  simulation model only if their owner opts in. *Superseded: Restricted Access data
  only if their owner opts in, Private data never.*

One behaviour is still provisional, and may change when the client decides:

- REWI's existing library of papers is not imported in bulk. A sysadmin can
  import it when REWI decides to.

The questions are listed in the architecture, under
[Risks and open questions](architecture.md#15-risks-and-open-questions).
