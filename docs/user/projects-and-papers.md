# Projects and papers

The **research project** is the portal's main unit of organization (R5). A
project connects the people who run it, the datasets it produced and the
papers that came out of it.

```mermaid
flowchart LR
  org[Lead organization] -->|owns| proj[Research project]
  partner[Partner organizations] -.->|partner_orgs| proj
  people([project_members<br/>PI, Co-I, Data Manager,<br/>Field Lead, Contributor]) -.-> proj
  ds1[Dataset] -->|research_project| proj
  ds2[Dataset] -->|research_project| proj
  paper[Paper] -->|research_projects| proj
  paper -->|related_datasets| ds1
  proj -->|rewi_facilities| fac[(Facilities)]
```

## Project pages

A project page (`/project/<name>`) shows:

- **Overview**: status (planned, active or complete), dates, principal
  investigator, funding, methods, focal taxa and a link to the project's
  own website;
- **Datasets** linked to the project. Datasets you cannot see are counted
  as "N restricted datasets", without their titles;
- **Papers** linked to the project;
- **People**: the project members and their roles;
- **Facilities**: a map of the project's facilities. Confidential
  facilities appear at their county centroid;
- **Effort**: survey effort from the project's data. Anonymous visitors see
  effort from PUBLIC data only. Logged-in users also see effort from data
  whose owners allow aggregate use.

![A project page with its datasets, papers, people and facility map](../assets/screenshots/project.png){ .screenshot }

**My projects** (`/dashboard/projects`) lists every project that names you
as a member.

Being a project member is for display and discovery only. It does **not**
give access to the project's data. Access always comes from your role in
the owning organization, or from a grant.

## Creating a project

Data Managers and Administrators create projects from **Projects** → **Add
project**. A project is owned by its lead organization and has its own
access tier (PUBLIC by default). Add partner organizations and members
under **People**.

## Linking a dataset to a project

Set **Research project** on the dataset form. Every dataset you upload
needs one, except harvested records. You can link only to a project you
are involved in, which means one of:

- you are a member of the project's lead or partner organization;
- you are listed in the project's members;
- you are a sysadmin.

This stops anyone attaching unrelated data to someone else's project.

A project is also the **study** for the dashboards' disclosure rule: a
number is shown only when it comes from at least 5 studies from 3 owners.
A dataset without a project counts as its own study.

## Papers

A paper (`/paper/<name>`) records a publication: DOI, title, authors (with
ORCID and affiliation), journal, year, abstract, a generated citation, and
whether it is open access. It links to projects (`research_projects`),
datasets (`related_datasets`), facilities and taxa.

- **Fill in from DOI.** On the paper form, enter the DOI and select **Fill
  in from DOI**. The fields are prefilled from Crossref.
- A DOI can be recorded only once.
- Papers are always PUBLIC, because they are metadata. A PDF can be
  attached only when the paper is open access.
- Papers imported in bulk belong to the sysadmin-owned **REWI Library**
  organization. Sysadmins import them with `ckan rewi-papers import --csv
  FILE --org rewi-library`. REWI's existing reference library is not
  imported in v1.

A dataset page lists the papers that cite it.
