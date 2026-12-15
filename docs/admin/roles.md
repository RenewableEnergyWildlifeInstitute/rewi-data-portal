# Roles and permissions

Each member of an organization has one of three roles. This page describes
the roles, lists what each role and each kind of outside user may do, and
explains the rules behind that list.

## Roles

The roles are CKAN's standard organization roles under REWI names. The API
and exported member lists use the CKAN names.

| Role | CKAN name | What it allows |
|---|---|---|
| Administrator | `admin` | Everything a Data Manager can do, plus managing members and deciding membership requests |
| Data Manager | `editor` | Creating, editing and deleting the organization's datasets, projects and papers, and deciding access requests |
| Viewer | `member` | Reading and downloading all of the organization's data, including Private and Restricted Access data |

Sysadmins can do everything in every organization.

![The members page, listing each member with their REWI role name](../assets/screenshots/members.png){ .screenshot }

## Permission matrix

The matrix covers one organization's datasets, projects and papers. A
logged-in non-member is a registered user with no role in that
organization.

| Action | Administrator | Data Manager | Viewer | Logged-in non-member | Anonymous |
|---|:-:|:-:|:-:|:-:|:-:|
| Find and read Public and Restricted Access metadata | yes | yes | yes | yes | yes |
| Find and read Private metadata | yes | yes | yes | – | – |
| Download Public files (not under embargo) | yes | yes | yes | yes | – |
| Download Restricted Access files, and Public files under embargo | yes | yes | yes | with an active grant, or as a listed member of the dataset's research project | – |
| Download Private files | yes | yes | yes | – | – |
| See previews and validation reports of files they can download | yes | yes | yes | yes | – |
| Request access to Restricted Access files, and to Public files under embargo | – | – | – | yes | – |
| Create, edit and delete datasets, projects and papers | yes | yes | – | – | – |
| Change a dataset's tier or its contribution to the Evidence Warehouse | yes | yes | – | – | – |
| Decide access requests and revoke grants | yes | yes | – | – | – |
| See the organization dashboard | yes | yes | yes, without requests and grants | – | – |
| See a dataset's full governance history | yes | yes | yes | titles only | titles only |
| Decide membership requests | yes | – | – | – | – |
| Add and remove members, and change their roles | yes | – | – | – | – |
| Ask to join | – | – | – | yes | – |

## Rules behind the matrix

The portal applies these rules:

- Access to files outside the owning organization comes only from a grant
  or from being listed in the **People** of the dataset's research project,
  so the matrix is complete. CKAN's dataset collaborators are switched off.
- Being listed among a project's people lets you download the project's
  Restricted Access datasets and its datasets under embargo, and nothing
  more: it gives no right to edit, and Private datasets cannot join
  projects. See
  [Projects and papers](../user/projects-and-papers.md#project-members).
- Nobody joins an organization without an Administrator's approval. See
  [Membership](membership.md).
- Only sysadmins create organizations, and no organization can be placed
  inside another.
- A user who belongs to no organization cannot create datasets.
- Outside the owning organization, a dataset's activity history shows
  titles only, because earlier versions can hold the exact study area and
  file locations. Members see the full history on the **Governance** tab.
- Only sysadmins can search for files by their location, so nobody else
  can probe for where a Restricted Access or Private file is stored.

## Choosing roles

Choose each member's role by what they need to do:

- Give the Viewer role to collaborators who need to read everything but
  should not change it.
- Give the Data Manager role to the people who prepare and upload data and
  who answer access requests.
- Keep Administrators few, but have at least two, so that the organization
  never depends on one person.
