# Projects and papers

A *research project* is the portal's main unit of organization. It connects
the people who run the project, the datasets it produced and the papers
that came out of it. This page describes project and paper pages, and how
to create them and link them to datasets.

```mermaid
flowchart LR
  org[Lead organization] -->|owns| proj[Research project]
  partner[Partner organizations] -.->|take part in| proj
  people([People<br/>principal investigator, co-investigator,<br/>data manager, field lead, contributor]) -.-> proj
  ds1[Dataset] -->|Research project| proj
  ds2[Dataset] -->|Research project| proj
  paper[Paper] -->|Research projects| proj
  paper -->|Datasets used| ds1
  proj -->|Facilities| fac[(Facilities)]
```

## Project pages

A project page, at `/project/<name>`, has these sections:

| Section | Shows |
|---|---|
| **Overview** | Status, dates, principal investigator, funding, methods, focal taxa, and a link to the project's website |
| **Datasets** | The linked datasets, with a count of those you cannot see |
| **Papers** | The linked papers |
| **People** | The members and their roles, and the lead and partner organizations |
| **Facilities** | A map and a table of the facilities studied, with each confidential facility at the centre of its county |
| **Effort** | Survey effort from the project's data: PUBLIC data only if you are not logged in, and also data whose owners allow aggregate use if you are |

![A project page, with its datasets (1), papers (2), people (3) and facility map (4)](../assets/screenshots/project.png){ .screenshot }

The **My Projects** tab of your **Dashboard** lists every project that
names you in **People**. Being named gives you no access to the project's
data. Access comes only from your role in the owning organization, or from
a grant.

## Papers

A paper, at `/paper/<name>`, records a publication: its DOI, title,
authors with their ORCID iD and affiliation, journal, year, abstract, a
generated citation, and whether it is open access. It links to the
projects it reports on, the datasets it used, and the facilities and taxa
it covers. A paper's description is always public. Papers imported in
bulk belong to the REWI Library organization.

## Creating a project

Data Managers and Administrators can create projects. To create one:

1. Select **Search** > **Projects** in the header, then **Add Project**.
2. Fill in the form. The **Lead organization** owns the project.
   **Visibility** decides who can see the project page, and is **Public**
   by default. Each dataset keeps its own access tier.
3. Name the other organizations taking part in **Partner organizations**,
   and the portal users working on the project in **People**.
4. Save the form.

## Linking a dataset to a project

Every dataset you upload belongs to the research project you choose in its
**Research project** field. Only harvested records have no project. You
can choose a project in any of these cases:

- you are a member of its lead or partner organization
- it names you in **People**
- you are a sysadmin

This stops anyone from attaching unrelated data to someone else's project.

The project is also the *study* for the dashboards' disclosure rule, which
shows a number only when it comes from at least 5 studies from 3 owners. A
dataset without a project counts as a study of its own. See
[The 5 studies from 3 owners rule](dashboards.md#the-5-studies-from-3-owners-rule).

## Adding a paper

Data Managers and Administrators can add papers. To add one:

1. Select **Search** > **Papers** in the header, then **Add Paper**.
2. Enter the DOI, and select **Fill in from DOI**. The portal copies the
   title, authors, journal and abstract from Crossref.
3. Choose the projects the paper reports on in **Research projects**. The
   same rule applies as for datasets. Name the datasets it analyses in
   **Datasets used**.
4. If the article is openly licensed, select **Open access**. Only then
   can you attach its PDF.
5. Save the form.

Each DOI can be recorded only once. If another paper already has the DOI,
the form names that paper.
