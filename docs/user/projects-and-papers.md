# Projects and papers

A *research project* is the portal's main unit of organization. It connects
the people who run the project, the datasets it produced and the papers
that came out of it. This page describes project and paper pages, and how
to create them and link them to datasets.

```mermaid
flowchart LR
  org[Lead organization] -->|owns| proj[Research project]
  partner[Collaborators] -.->|collaborate on| proj
  funder[Funding organizations] -.->|fund| proj
  people([People<br/>principal investigator, co-investigator,<br/>data manager, field lead, contributor]) -.-> proj
  ds1[Dataset] -->|Research project| proj
  ds2[Dataset] -->|Research project| proj
  paper[Paper] -->|Research projects| proj
  paper -->|Datasets used| ds1
  proj -->|Facilities| fac[(Facilities)]
```

## Project pages

A project page, at `/project/<name>`, has two tabs:

- **Overview** (the page itself) has the sections below.
- **Datasets**, at `/project/<name>/datasets`, lists the linked datasets, with a count of those you cannot see.

| Section | Shows |
|---|---|
| **Description** | What the project studies, and why |
| **Key questions** | The research questions the project sets out to answer, when the project lists them |
| **Focal taxa**, **States**, **Methods** | The project's own focal taxa and methods, plus the taxa, states and data types of its datasets |
| **Collaborators** | The lead organization, the collaborating organizations and the funding organizations |
| **Papers** | The linked papers |
| **Facilities** | A map and a table of the facilities studied, with each confidential facility at the centre of its county |
| **Effort** | Survey effort from the project's data: Public data only if you are not logged in, and also data whose owners contribute them to the Evidence Warehouse if you are. Data under embargo are left out |
| **Details** | Status, dates and the other recorded fields |

People are not shown on project pages, and you cannot search for
projects by person. The principal investigator and the **People** list
are kept with the project's record; the list decides who may link data
to the project (see below).

Signed-in users can **Follow** a project from its **At a glance** box.
Changes to a followed project appear in the **News feed** on your
**Dashboard**.

Because a project carries its datasets' taxa and states, the **Taxa** and
**States** filters on `/search` find the project as well as the datasets.
The **Projects** tab of **Browse** has the same **Taxa** and **States**
filters.

A dataset page's **Research Projects** tab lists the projects the dataset
is used in: the project it belongs to, and the projects of papers that cite
it.

An organization's page opens on its **About** tab: its description and
how many research projects, datasets, species and states it covers. Its
other tabs, in order, are:

- **Dashboard**, for members of the organization and sysadmins only; see
  [Organization dashboard](../admin/org-dashboard.md).
- **Datasets**, which lists its datasets only, not its projects or papers.
  The **Access** filter narrows them by tier; members also see its
  Private datasets.
- **Research Projects**, which lists the projects it leads and those it
  collaborates on, marked **Lead** or **Collaborator**.
- **Papers**, which lists the papers it publishes.
- **Members**, which lists its members and their roles.
- **Activity Stream**, its latest changes.
- **Access requests** and **Membership requests**, for the people who
  decide them; see [Access requests](../admin/access-requests.md) and
  [Membership](../admin/membership.md).

![A project page, with its datasets (1), papers (2) and facility map (4)](../assets/screenshots/project.png){ .screenshot }

The **My Projects** tab of your **Dashboard** lists every project that
names you in **People**. Being named lets you download the files of the
project's Restricted Access datasets and of its datasets under embargo
(see [Project members](#project-members)); it gives no other rights.

## Papers

A paper, at `/paper/<name>`, records a publication: its DOI, title,
authors with their ORCID iD and affiliation, journal, year, abstract, a
generated citation, and whether it is open access. It links to the
projects it reports on, the datasets it used, and the facilities and taxa
it covers. A paper's description is always public. Papers imported in
bulk belong to the REWI Library organization.

## Creating a project

Data Managers and Administrators can create projects. To create one:

1. Select **Browse** in the header, then the **Projects** tab, then
   **Add Project**.
2. Fill in the form. The **Lead organization** owns the project.
   **Visibility** is **Public** (the default) or **Restricted Access**;
   both show the project page to everyone, because a project page holds
   no data. Projects cannot be Private, so an organization that is hidden
   from other users cannot lead one; its people can still be listed in
   another organization's project. Each dataset keeps its own access tier.
3. List the project's **Key questions**, and the organizations that fund
   it in **Funding organizations** (for example the Renewable Energy
   Wildlife Research Fund, REWRF). Funders need not be portal
   organizations.
4. Add the other organizations working on it in **Collaborators**: type
   part of a name to search, and pick as many as you need. Add the portal
   users working on the project in **People**.
5. Save the form.

## Joining a project from another organization

If you work on a project but your organization is not its lead or one of
its collaborators, ask to join it as a person:

1. Open the project page and select **Request to join** in the
   **Collaborators** section. You must be logged in.
2. Choose your role and, optionally, write a message to the project
   leads, then select **Send request**.
3. The Administrators of the lead organization approve or deny the
   request. You get an email either way.

Approval adds you to the project's **People**, so you can link your
datasets and papers to it. It also lets you download the files of the
project's Restricted Access datasets, and of its datasets under embargo,
without requesting access (see [Project members](#project-members)). Your
own organization is not added to the project or named on it. Until
the decision you can withdraw the request from the same page.

## Linking a dataset to a project

Every Public or Restricted Access dataset you upload belongs to the
research project you choose in its **Research project** field. Private
datasets cannot join a project, so they and harvested records have no
project. The form refuses a Private dataset with a project, and refuses to
make a linked dataset Private: remove the project from the dataset first,
or keep it Public or Restricted Access. You can choose a project in any of
these cases:

- you are a member of its lead organization or of a collaborating organization
- it names you in **People**
- you are a sysadmin

This stops anyone from attaching unrelated data to someone else's project.

### Project members

Linking a dataset to a project shares its files with the people listed in
the project's **People**: they can download the files of every Restricted
Access dataset linked to the project, and of every linked dataset under
embargo, without requesting access. The dataset form says so next to
**Research project**. Members of the lead or a collaborating organization
get this only if they are listed themselves, and being listed gives no
other rights. Public files are open to every logged-in user anyway, and
Private datasets are never shared this way.

The project is also the *study* for the dashboards' disclosure rule, which
shows a number only when it comes from at least 5 studies from 3 owners. A
dataset without a project counts as a study of its own. See
[The 5 studies from 3 owners rule](dashboards.md#the-5-studies-from-3-owners-rule).

## Adding a paper

Data Managers and Administrators can add papers. To add one:

1. Select **Browse** in the header, then the **Papers** tab, then
   **Add Paper**.
2. Enter the DOI, and select **Fill in from DOI**. The portal copies the
   title, authors, journal and abstract from Crossref.
3. Choose the projects the paper reports on in **Research projects**. The
   same rule applies as for datasets. Name the datasets it analyses in
   **Datasets used**. Only Public and Restricted Access datasets can be
   listed; a Private dataset is refused, and a dataset a paper lists
   cannot be made Private until it is removed from the paper.
4. If the article is openly licensed, select **Open access**. Only then
   can you attach its PDF.
5. Save the form.

Each DOI can be recorded only once. If another paper already has the DOI,
the form names that paper.
