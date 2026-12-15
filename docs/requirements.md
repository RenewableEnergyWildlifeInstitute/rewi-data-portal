# Requirements

This page holds the client's original brief for the portal (2026-10-14),
numbered R1 to R32, and the client review that followed (2026-11-19,
C1 to C13). Other pages cite a requirement by its number, for example
[R21](#r21), and link here.

Each requirement has three parts:

- **The brief:** the client's words, verbatim apart from numbering. It is
  never edited, so it shows what was asked for, not how the portal works today.
- **How it is met:** the current design, in a sentence or two, with a link
  to the [architecture](architecture.md) section that explains it.
- **Decisions:** where a later client decision changed or settled what the
  requirement means, with its date. Where a decision and the brief
  disagree, the decision is what the portal does.

**Where** names the build-plan component (`docs/build-plan.json`) and the
main paths. `ext/` is short for
`ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/`.

The requirements are grouped by topic below. In number order:

| # | Requirement | # | Requirement |
|---|---|---|---|
| [R1](#r1) | Three ways to share data | [R17](#r17) | Self sign-up |
| [R2](#r2) | Metadata open to all, downloads for signed-in users | [R18](#r18) | Organizations accept members |
| [R3](#r3) | A database for CKAN and a cumulative database | [R19](#r19) | Only organization members upload |
| [R4](#r4) | Name the cumulative database | [R20](#r20) | Non-members download Public data only |
| [R5](#r5) | Research projects as the primary unit | [R21](#r21) | The three sharing terms |
| [R6](#r6) | Deployable with Docker | [R22](#r22) | Organization roles |
| [R7](#r7) | rewi.org styling | [R23](#r23) | Organization dashboard |
| [R8](#r8) | New package types, and data that is not a package | [R24](#r24) | Public statistics |
| [R9](#r9) | Warn that non-package data are unvalidated | [R25](#r25) | Dashboards and a simulation app for signed-in users |
| [R10](#r10) | Unvalidated data stay as files | [R26](#r26) | No joining an organization directly |
| [R11](#r11) | Validate on upload and change | [R27](#r27) | Only admins add members |
| [R12](#r12) | Track changes for governance | [R28](#r28) | Flat organizations |
| [R13](#r13) | More package types later | [R29](#r29) | Room for new visualizations and apps |
| [R14](#r14) | DCAT harvesting and crosswalk | [R30](#r30) | Hosting under $10,000 a year |
| [R15](#r15) | US coverage maps | [R31](#r31) | Documentation for four audiences |
| [R16](#r16) | One search for datasets, projects and papers | [R32](#r32) | Frictionless data packages, not Trapper |

## The brief

> I would like you to work on a unified data management portal that uses
> CKAN as a base and utilizes frictionless data packages to validate
> information on wildlife data observations.

## Access and sharing

### R1. Three ways to share data {#r1}

> The system should allow users to publish their data openly, publish only the metadata for their data packages, or keep their data packages private.

**How it is met:** every dataset has one access tier: Public, Restricted
Access (stored as `meta_only`) or
Private. The tier sets CKAN's `private` flag, and downloads, previews and
the API are gated by it. See [architecture §6.1](architecture.md#61-tier-model).

**Decisions:** the default tier is Restricted Access, the cautious choice.

**Where:** `access`: `ext/access/validators.py`, `ext/schemas/rewi_dataset.json`.

### R2. Metadata open to all, downloads for signed-in users {#r2}

> The system should only allow data download for registered users, but all metadata should be discoverable without logging in.

**How it is met:** Public and Restricted Access metadata can be found
without logging in. Anonymous visitors are sent to the login page when
they try to download, and never see previews or DataStore tables. See
[architecture §6.4](architecture.md#64-enforcement-points) (E1 to E8).

**Decisions:** Private metadata is not discoverable: a Private record
answers "not found" to anyone outside its organization, as [R21](#r21) requires.

**Where:** `access`: `ext/access/auth.py`, `ext/access/middleware.py`.

### R17. Self sign-up {#r17}

> The system should allow users to sign up for an account

**How it is met:** anyone can register through the web form, protected by
reCAPTCHA and email verification. Visitors cannot create accounts through
the API. See [architecture §6.4](architecture.md#64-enforcement-points), "Sign-up".

**Where:** `access`: `ckan/config/ckan.ini.d/20-access.ini`, `ext/access/verification.py`.

### R18. Organizations accept members {#r18}

> The system should allow for organizations to accept members

**How it is met:** a signed-in user can ask to join an organization. Its
Administrators approve or deny the request and choose the role, or add
members directly. See [architecture §6.3](architecture.md#63-membership).

**Where:** `access`: `ext/access/membership.py`.

### R19. Only organization members upload {#r19}

> The system should NOT allow members who are NOT part of an organization to upload data

**How it is met:** creating a dataset needs the Data Manager or
Administrator role in some organization; datasets without an organization
are refused (enforcement point E9).

**Where:** `access`: `ckan/config/ckan.ini.d/20-access.ini`.

### R20. Non-members download Public data only {#r20}

> The system should allow members who are NOT part of an organization to download ONLY PUBLIC data

**How it is met:** a signed-in user outside the owning organization can
download Public files. The one exception is a time-limited grant that a
Restricted Access dataset's owner approves ([R21](#r21)). See
[architecture §6.1](architecture.md#61-tier-model), "R20 vs R21".

**Decisions:** 2026-12-14: a second owner-chosen exception: people listed
as members of a research project can download the project's non-Public
datasets, embargoed or not.

**Where:** `access`: `ext/access/auth.py` (`rewi_resource_download`).

### R21. The three sharing terms {#r21}

> The system should allow for data sharing under 3 different terms. PUBLIC: CC-A, META-ONLY: Metadata are made public, but requests for data are routed to the owners, who may grant time-limited download priviiges, and PRIVATE: Owning organizations are the only ones who can see these data

**How it is met:** each tier carries one licence, set from the tier.
Restricted Access requests go to the owning organization, whose Data
Managers and Administrators approve or deny them; an approved grant has
an expiry date and can be revoked. Private records are visible only to the
owning organization and sysadmins. The terms themselves are published
as the documentation's [Access terms](access-terms/index.md), which the
portal's footer and the request-access form link to. See
[architecture §6.1](architecture.md#61-tier-model) and
[§6.5](architecture.md#65-restricted-access-request-and-grant-workflow).

**Decisions:**

- 2026-12-08: "CC-A" was read as CC BY 4.0, with CC0 also allowed.
  **Superseded 2026-12-11:** one licence per tier. Public is CC BY-SA 4.0,
  Restricted Access is "owner-managed" (files shared by owner grant) and
  Private is "hidden". Papers and harvested records keep their source licence.
- 2026-12-14 (supersedes "pooling follows the licence" of 2026-12-11):
  the licence covers the files, and **contributing to the Evidence
  Warehouse** is a separate consent, open to every tier. Public data are
  always contributed; Restricted Access and Private data only if the owner
  chooses, and the owner can start or stop at any time. Contributing lets
  REWI analyse and pool the data and grant outside analysts Warehouse
  access after a request REWI approves; the contributing organizations are
  notified. Owners can also **embargo** a dataset until a date, holding back
  both file downloads and contribution; both are released when it ends.
  See [architecture §6.7](architecture.md#67-evidence-warehouse-contribution-and-embargo).
  2026-12-15: turning contribution on needs the owner to confirm "I confirm
  that I have the appropriate permissions and data sharing agreements to
  contribute this data.", and the embargo reason is optional.
- 2026-12-14: Private stays, described honestly: it is hidden from other
  users, but REWI's platform administrators can reach every file. Private
  datasets cannot join research projects ([R5](#r5)).
- The brief's three terms are labelled Public, Restricted Access and Private
  on the portal and in the documentation; the stored values are `public`,
  `meta_only` and `private` (2026-12-14).

**Where:** `access`: `ext/access/`.

### R22. Organization roles {#r22}

> The system should allow organizations to have different roles: Administrator, Data Manager, Viewer

**How it is met:** CKAN's admin, editor and member roles are shown as
Administrator, Data Manager and Viewer. See [architecture §6.2](architecture.md#62-roles).

**Where:** `access`: `ext/access/templates/organization/`.

### R26. No joining an organization directly {#r26}

> The system should NOT allow registered users to directly join an organization.

**How it is met:** CKAN has no self-join, and a membership request
([R18](#r18)) grants nothing until an Administrator approves it.

**Where:** `access`.

### R27. Only admins add members {#r27}

> The system should only allow Superadmins and Organization admins to add registered users to their organization

**How it is met:** adding a member, directly or by approving a request,
needs CKAN's `membership` permission, which only organization
Administrators and sysadmins hold. Dataset collaborators are turned off.

**Where:** `access`.

### R28. Flat organizations {#r28}

> Organization structure should be flat, not hierarchical

**How it is met:** no hierarchy plugin is installed, roles do not cascade,
and organizations cannot be placed inside one another.

**Where:** `access`: `ext/access/flat_orgs.py`.

## Data and the Evidence Warehouse

### R3. A database for CKAN and a cumulative database {#r3}

> The system should use a database cluster whereby CKAN has it's own database and a [cumulative database] where individual tables within data packages are added to matching related tables so that a superuser could, for example, query the camera trap observations, wildlife movement tracks, facility characteristics, research efforts, papers published, facility operations schedules, associated with any given facility.

**How it is met:** one PostgreSQL/PostGIS cluster holds the databases
`ckan`, `datastore` and `rewi_evidence` (the Evidence Warehouse). Validated
packages whose owners contribute them are loaded into its domain tables,
linked by facility. REWI analysts query it through named `wh_analyst`
logins, outside analysts whom REWI approves through expiring `wha_` logins
limited to their grant, and sysadmins see a facility's counts on its
dossier page. See
[architecture §1](architecture.md#1-the-cumulative-database).

**Decisions:** 2026-12-08: research effort is built into each data package
(for example a survey's search time and observers) and derived from it;
there is no separate effort type. 2026-12-14: only datasets whose owners
contribute them are loaded, so REWI analysts see contributed data only
([R21](#r21)). 2026-12-15: approved outside analysts get expiring logins
that read only the contributed data in their grant's scope.

**Where:** `warehouse`: `ext/warehouse/`; `infra`: `deploy/postgres/initdb/`.

### R4. Name the cumulative database {#r4}

> Come up with a better, more descriptive name for the [cumulative database] and determine if it should actually be multiple databases.

**How it is met:** it is the **REWI Wildlife Evidence Warehouse**, one
database (`rewi_evidence`) split into one schema per domain, because the
central question ("everything for facility X") joins every domain. See
[architecture §1](architecture.md#1-the-cumulative-database).

**Where:** `warehouse`; `docs`: `docs/maintainer/warehouse.md`.

### R8. New package types, and data that is not a package {#r8}

> The system should be extensible to new data package types, but also accept non-data package data.

**How it is met:** package types are registered from data folders. Files
that are not a data package are accepted as the pseudo-type `unvalidated`.
See [architecture §4](architecture.md#4-data-package-type-plugin-contract).

**Where:** `packages`: `ext/registry.py`, `ext/package_types/`.

### R9. Warn that non-package data are unvalidated {#r9}

> Non-data package data should come with a warning that they are unvalidated

**How it is met:** the uploader must acknowledge the warning, and the
dataset page, file pages and search results show it. Harvested records
show a variant naming their source. See
[architecture §4.6](architecture.md#46-unvalidated-data).

**Where:** `packages`: `ext/templates/rewi/snippets/unvalidated_warning.html`.

### R10. Unvalidated data stay as files {#r10}

> Unvalidated data should only be stored as blobs and should not have it's components split out into tables in the [cumulative database]

**How it is met:** three guards keep unvalidated files out of tables:
xloader skips them, ckanext-validation skips them, and the Warehouse
loader refuses them. Only a hash and file details are recorded. See
[architecture §4.6](architecture.md#46-unvalidated-data).

**Where:** `packages` and `warehouse`.

### R11. Validate on upload and change {#r11}

> Validation should occur when a dataset is uploaded or modified

**How it is met:** each file is validated against its Table Schema when it
is added or changed (small files at once, large ones in the background),
and the whole package is validated again whenever its files change. See
[architecture §5](architecture.md#5-ingest-validation-and-promotion-pipeline).

**Where:** `packages`: `ext/packages/`.

### R12. Track changes for governance {#r12}

> Dataset modifications should be tracked to show governance

**How it is met:** CKAN's activity stream, the `rewi_audit` table,
validation history and Warehouse load records are merged on each
dataset's Governance tab. See [architecture §5.4](architecture.md#54-governance-trail).

**Where:** `access`: `ext/access/audit.py`; `warehouse` lineage.

### R13. More package types later {#r13}

> The system should be extensible to the addition of other data package types

**How it is met:** a new type is a folder with a `package_type.yaml`
manifest, in the extension, in a configured path, or shipped by another
plugin; no core code changes. See
[Package types](developer/package-types.md).

**Decisions:** 2026-12-08: the old flat validation templates and their
compatibility type `legacy_table_v1` were dropped. 2026-12-11: the
standards profile was renamed REWI Solar Observational
(`rewi_solar_observational_1_0_0`); REWI standards are vendored from the
rewi_portal-standards repository at a pinned commit. 2026-12-14: renamed
again, to REWI Observational (`rewi_observational_1_0_0`), because the
observations span solar, wind and transmission sites; a migration moves
existing datasets. The new REWI Passive Acoustic profile is the type
`rewi_passive_acoustic_1_0_0`, validated and stored but not yet loaded
into the Warehouse. 2026-12-15: REWI Camera Trap (`rewi_camera_trap_1_0_0`),
Camtrap DP 1.0.2 with REWI names and the REWI core tables, is the preferred
type for new camera data, so camera, acoustic and survey data share sites,
sampling locations and taxa; it is validated and stored only until the
`camtrap` Warehouse schema is extended. `classification_runs` is now a core
table shared by Passive Acoustic and Camera Trap.

**Where:** `packages`; `warehouse` mappings.

### R14. DCAT harvesting and crosswalk {#r14}

> The system should allow for scraping and database crosswalk using the DCAT standard

**How it is met:** the portal publishes DCAT-US 3 and schema.org metadata,
harvests other DCAT catalogues (metadata only), and keeps a field
crosswalk. See [architecture §9](architecture.md#9-dcat-publishing-harvesting-and-crosswalk)
and the [DCAT crosswalk](developer/dcat-crosswalk.md).

**Where:** `dcat`: `ext/dcat/`.

### R32. Frictionless data packages, not Trapper {#r32}

> The system should not be deploying applications like Trapper. Instead, it should be designed to accept frictionless data packages. Data uploaders should be able to select which defined frictionless data schema their upload adheres to, which is then validated

**How it is met:** Trapper is not deployed. Uploaders choose the dataset's
package type and each file's role, then the files and the package are
validated with Frictionless. A `datapackage.json` or `.zip` can also be
imported. See [architecture §4](architecture.md#4-data-package-type-plugin-contract).

**Where:** `packages`.

## Research projects and search

### R5. Research projects as the primary unit {#r5}

> A primary unit of organization should be the "research project" which connects users, datasets, and published papers.

**How it is met:** projects and papers are CKAN dataset types. A dataset
links to its project, a paper to its projects and datasets, and a project
lists its members. See
[architecture §7](architecture.md#7-research-project-as-the-primary-unit-papers).

**Decisions:** 2026-11-19 (client review C5): people are stored on a
project but not shown or searchable. 2026-12-08: a "study" for the 5/3
rule ([R25](#r25)) is the research project; a dataset in no project is its
own study. 2026-12-14: a dataset in a research project, or listed by a
paper, must be Public or Restricted Access, so that its metadata can be
discovered; Private datasets cannot join projects, and projects themselves
can no longer be Private, so hidden organizations cannot lead them. People
listed as project members can download the project's non-Public datasets
([R20](#r20)).

**Where:** `research`: `ext/research/`, `ext/schemas/rewi_project.json`, `ext/schemas/rewi_paper.json`.

### R16. One search for datasets, projects and papers {#r16}

> The system should include a unified search portal that returns datasets, research projects, and papers

**How it is met:** Browse (`/search`) runs one search across datasets,
projects and papers, with an Organizations tab. A record is found there
only through the metadata every record type shares. See
[architecture §8](architecture.md#8-unified-search).

**Decisions:** 2026-12-04: Browse is the only listing page; the old
`/dataset`, `/project`, `/paper` and `/organization` lists redirect to its tabs.

**Where:** `research`: `ext/research/views.py`, `ext/research/search_params.py`, `ext/research/indexing.py`.

## Insights and apps

### R15. US coverage maps {#r15}

> The system should include high-level visualizations about the coverage of data across the united states

**How it is met:** a public coverage map at `/insights/coverage`, by state
and on a 50 km hexagon grid. See [architecture §10](architecture.md#10-visualisations-and-apps).

**Where:** `insights`: `ext/insights/`, `ext/insights/marts/`.

### R23. Organization dashboard {#r23}

> The system should provide organizations with a dashboard so that they may see the status of their data contributions and how often they have been accessed.

**How it is met:** `/organization/<id>/dashboard` shows validation and
Warehouse load status, which datasets are contributed to the Evidence
Warehouse (with a Contribute action) and which are under embargo, pending
requests and grants, outside analysts' Warehouse access covering the
organization's data, downloads and page views. See [architecture §10.3](architecture.md#103-pages-rewi_insights).

**Where:** `insights` and `access` (`rewi_download_stats`).

### R24. Public statistics {#r24}

> The system should include high-level summary statistics and dashboards viewable by any users

**How it is met:** `/insights` and the home page's stat cards. Dataset
counts include Restricted Access datasets, whose descriptions are public;
measures taken from the data, such as species and camera-trap days, come
from Public data only. The home page's Browse row counts what anyone can
find (Public and Restricted Access records), so it is the same for every
visitor. See [architecture §10.2](architecture.md#102-marts-and-tier-rules).

**Where:** `insights`; `theme` (home page).

### R25. Dashboards and a simulation app for signed-in users {#r25}

> The system should include other summary dashboards and simple simulation apps for logged in users. For example, roughly, where are data (summarized by state when a state has 5 studies from 3 owners) and a simulation app for the question: if I place a solar facility in X region with Y building and management methods, placed in Z landscape, what wildlife would I expect to see using camera trapping?

**How it is met:** `/insights/explore` shows pooled statistics only where a
figure rests on at least 5 studies from 3 owners (the "5/3 rule"). The
solar camera-trap simulator at `/apps/solar-camtrap-sim/` predicts
detections from a model trained on pooled data, built on the `rewicov`
covariate package. See [architecture §10](architecture.md#10-visualisations-and-apps).

**Decisions:** 2026-12-08: a study is a research project, or a dataset in
no project. 2026-12-14: Restricted Access and Private data feed these
views only if their owners contribute them to the Evidence Warehouse (see
[R21](#r21)).

**Where:** `insights`; `simapp`: `apps/solar-camtrap-sim/`, `apps/spatcovext/`.

### R29. Room for new visualizations and apps {#r29}

> The system should be extensible to hosting new visualizations and apps

**How it is met:** apps are added as insight pages from a plugin, as
containers listed in `apps/registry.yaml` (signed-in access checked by the
portal), or as resource views. See [Apps](developer/apps.md).

**Where:** `apps-platform`: `ext/apps/`, `apps/registry.yaml`.

## Platform

### R6. Deployable with Docker {#r6}

> The system should be deployable using Docker.

**How it is met:** one Docker Compose project with pinned images. See
[architecture §3](architecture.md#3-containers) and [Install](maintainer/install.md).

**Where:** `infra`: `deploy/`, `ckan/Dockerfile`.

### R7. rewi.org styling {#r7}

> The system should follow the styling found on rewi.org

**How it is met:** the `rewi_theme` plugin carries REWI's colours, fonts,
header, footer, cards and buttons, with contrast fixes for accessibility.
See [architecture §11](architecture.md#11-styling-rewi_theme).

**Where:** `theme`: `ext/theme/`.

### R30. Hosting under $10,000 a year {#r30}

> The system should be optimized for low-cost hosting options (<$10,000 per year)

**How it is met:** one VM, about $2,750 a year of infrastructure on AWS
Lightsail or less elsewhere, and under $10,000 including contracted
maintenance. See [architecture §13](architecture.md#13-hosting-and-cost)
and [Costs](maintainer/costs.md).

**Where:** `infra`; `docs`.

### R31. Documentation for four audiences {#r31}

> The system should include documentation for users, administrators, maintainers, and developers which utilize both descriptions and figures which help those roles understand how they are intended to utilize the system

**How it is met:** this MkDocs site, with sections for users, organization
administrators, maintainers and developers, Mermaid diagrams, screenshots
and the Warehouse diagrams. See [Documentation](developer/docs.md).

**Where:** `docs`: `docs/`, `mkdocs.yml`.

## Starting points (per client, 2026-10-14)

- `ckan/extensions/ckanext-rewi_schemas` — imported from `~/dev/ckanext-rewi_schemas` (with history). That repository has since dropped its CKAN plugin and become [rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards), which the portal vendors (see [package types](developer/package-types.md#types-vendored-from-the-rewi-portal-standards))
- `apps/spatcovext` — imported from `~/dev/spatCovExt` (with history, plus uncommitted working changes)

## Client review (2026-11-19)

Verbatim apart from numbering. Decisions taken with the client on the same
day are noted in brackets.

- C1. Test: data contribution to projects that you are a partner on
- C2. UI modification: Projects Search: Groups needs to be dropped from side panel
- C3. UI modification: Side bar panel should include Taxa, States
- C4. UI modification: Projects Details: Deduplicate description
- C5. UI modification: Projects Details: Do not show People related projects or allow users to search by people related to projects.
- C6. New field: Projects: Funding Organizations (for note, REWRF would be a funding organization)
- C7. Field Renaming: Projects: Redefine Partners into: Collaborators
- C8. New field: Projects: Key Questions
- C9. UI modification: Apps and Tools renamed to Apps and Insights
- C10. Test: Activity stream and governance changes
- C11. Test: "Follow" feature for projects
- C12. New Feature: Turning on comments for datasets [signed-in users read and post; new comments wait for approval except from trusted authors; moderators are org Administrators and sysadmins]
- C13. New Feature: DOI minting to datasets and papers [sysadmins only; built against the DataCite test system until REWI has a DataCite repository]
