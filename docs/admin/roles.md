# Roles and permissions

An organization has three roles (R22). They are CKAN's standard roles under
REWI names. The CKAN name appears in the API and in exported member lists.

| REWI role | CKAN role | In one line |
|---|---|---|
| **Administrator** | `admin` | Manages members, and can do everything a Data Manager can |
| **Data Manager** | `editor` | Publishes and edits the organization's data; decides access requests |
| **Viewer** | `member` | Reads and downloads all of the organization's data, including PRIVATE and META-ONLY |

## Permission matrix

The matrix below is for one organization, *Org*, and covers its datasets,
projects and papers. "Logged in, not a member" means a registered user
with no role in *Org*. Sysadmins can do everything.

| Action | Administrator | Data Manager | Viewer | Logged in, not a member | Anonymous |
|---|:-:|:-:|:-:|:-:|:-:|
| Find and read PUBLIC and META-ONLY metadata | yes | yes | yes | yes | yes |
| Find and read PRIVATE metadata | yes | yes | yes | – | – |
| Download PUBLIC files | yes | yes | yes | yes (R20) | – (log in) |
| Download META-ONLY files | yes | yes | yes | only with an active grant (R21) | – (log in) |
| Download PRIVATE files | yes | yes | yes | – | – |
| See previews and validation reports of files they can download | yes | yes | yes | yes | – |
| Request access to META-ONLY files | – | – | – | yes | – |
| Create, edit and delete datasets, projects and papers | yes | yes | – | – (R19) | – |
| Change a dataset's tier or aggregate use | yes | yes | – | – | – |
| Decide access requests; revoke grants | yes | yes | – | – | – |
| See the organization dashboard | yes | yes | yes, without downloader details | – | – |
| See full governance history (snapshots, decisions, loads) | yes | yes | yes | titles only | titles only |
| Approve or deny membership requests | yes | – | – | – | – |
| Add, remove or change members' roles | yes (R27) | – | – | – | – |
| Ask to join | – | – | – | yes (R18) | – |
| Join without approval | – | – | – | **no** (R26) | – |
| Create organizations or sub-organizations | – | – | – | – | – |

Notes:

- **Only sysadmins create organizations.** Users cannot
  (`ckan.auth.user_create_organizations = false`), and no organization can
  be placed inside another (R28).
- **Dataset collaborators are switched off**
  (`ckan.auth.allow_dataset_collaborators = false`). All access comes from
  organization roles and META-ONLY grants, so the matrix above is complete.
- **Project membership grants nothing.** Being listed on a project's People
  is for display and discovery only. See
  [Projects and papers](../user/projects-and-papers.md).
- **Outsiders see activity as titles only.** CKAN 2.11 would hand full
  dataset snapshots (exact study area, file URLs) to anyone who can see a
  dataset's activity stream. The portal shrinks each entry to a title-only
  stub for everyone except sysadmins and members of the owning organization
  (`access/activity.py`), and refuses them `activity_data_show` and
  `activity_diff`. Members keep the full history on the Governance tab.
- **File locations are not searchable.** `resource_search` refuses `url:`
  queries from anyone but a sysadmin, so nobody can probe for where a
  META-ONLY or PRIVATE file is stored. See
  [Plugins and hooks, E4 and E11](../developer/plugins-and-hooks.md).
- **Uploads need an organization.** Users outside every organization cannot
  create datasets (`ckan.auth.create_dataset_if_not_in_organization =
  false`, `ckan.auth.create_unowned_dataset = false`).

## Choosing roles

- Give **Viewer** to collaborators who need to read everything but should
  not change it.
- Give **Data Manager** to the people who prepare and upload data and who
  answer access requests.
- Keep **Administrators** few: at least two, so the organization never
  depends on one person.

![The members page with the REWI role names](../assets/screenshots/members.png){ .screenshot }
