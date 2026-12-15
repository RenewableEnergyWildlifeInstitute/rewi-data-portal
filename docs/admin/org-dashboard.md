# Organization dashboard

The organization dashboard shows the state of your organization's data and
how often it is used. Members of the organization, in any role, and
sysadmins can open it. Nobody else can. To open it, select the
**Dashboard** tab on the organization page, the second tab after **About**.

![The organization dashboard, with its Datasets (1), Evidence Warehouse contribution (2), Wildlife Evidence Warehouse (3), Pending requests (4), Grants in force (5) and Downloads (6) panels outlined](../assets/screenshots/org-dashboard.png){ .screenshot }

## Panels

Each panel opens with a heading band, in this order:

| Panel | What it shows |
|---|---|
| **Datasets** | How many datasets the organization owns, Private ones included (research projects, papers and drafts are not counted; the **Datasets** figure in the page's left-hand column and on the **About** tab counts the same way), datasets by access tier and by package type, package and file validation results, and **Needing attention**: every dataset that failed validation, linked to its report |
| **Evidence Warehouse contribution** | Four figures (**In the Warehouse**, **Valid, not contributed**, **Contributed, waiting**, **Under embargo**) and three lists: valid datasets that are not contributed, contributed datasets not yet in the Warehouse with the reason, and embargoes. See [Evidence Warehouse contribution](#evidence-warehouse-contribution) |
| **Wildlife Evidence Warehouse** | **Latest load per dataset**, with each load's status ("Loaded", "Load failed", "Not contributed", "Embargoed until" a date, "Withdrawn", ...), rows and warnings, the rows in each Warehouse table, and **Facility keys to review** |
| **Pending requests** | Pending access and membership requests, linked to their queues |
| **Grants in force** | The download grants that have not expired, with the dataset or file, who holds them and their end dates. To revoke one, use the [**Access requests**](access-requests.md) tab |
| **Warehouse access grants** | Outside researchers' Warehouse access that covers your data (every member sees it). See [Warehouse access grants](#warehouse-access-grants) |
| **Downloads** | The number of distinct people who downloaded, downloads per month by tier and channel, and the most downloaded files |
| **Page views** | Dataset page views per month, and the most viewed datasets |
| **Recent activity** | The organization's latest changes |

A failed Warehouse load leaves the previous successful load in place.
[Facility review](facility-review.md) explains the facility keys.

Viewers do not see the **Pending requests** and **Grants in force**
panels, and only Administrators see the pending membership requests. The dashboard
never shows who downloaded.

## Evidence Warehouse contribution

This panel follows **Datasets**. Its figures count every dataset of the
organization; the lists name them.

![The Evidence Warehouse contribution panel: its four figures, the valid datasets not contributed with their Contribute buttons (1), and the embargoes (2)](../assets/screenshots/org-dashboard-contribution.png){ .screenshot }

| List | What it shows |
|---|---|
| **Valid, not contributed** | Restricted Access and Private datasets that passed validation but are not contributed, with their access level and validation date. Harvested records are not listed |
| **Contributed, not yet in the Warehouse** | Each contributed dataset that is not loaded yet, with one reason and a link to fix it: under embargo (edit the embargo), validation failed (see what to fix), validation pending, loading, load failed or waiting to be loaded (the load history on the **Governance** tab) |
| **Embargoes** | Every dataset under embargo: the end date, the days left, whether it will load into the Warehouse when the embargo ends, and the reason, if one was given. Embargoes that end within 14 days are marked **Ending soon**; the organization's Administrators and Data Managers also get an email reminder. **Edit** opens the dataset form, where you can extend, shorten or lift the embargo |

Administrators and Data Managers (and sysadmins) can contribute from the
first list: **Contribute** on a row, or tick several rows and select
**Contribute selected** (up to 25 at a time). Before anything is saved, a
dialog asks you to confirm:

> I confirm that I have the appropriate permissions and data sharing
> agreements to contribute this data.

The dataset is then saved as you, with the same checks as the dataset form.
The **Governance** tab of each dataset records the change, marked "from the
dashboard" and "consent confirmed". The data are loaded automatically once
the dataset is valid and not under embargo. The page then reports, per
dataset, whether it was contributed, already contributed or could not be
changed, and why.

To stop contributing, edit the dataset and untick **Contribute to the
Evidence Warehouse**: this removes its data from the Warehouse and from
pooled results, so it is not offered on the dashboard. See
[Tiers, contribution and embargo](tiers-and-aggregate-use.md).

Viewers see the figures and lists but no buttons or **Edit** links.

## Warehouse access grants

Every member sees the outside researchers REWI has given
[Warehouse access](warehouse-access.md) that covers your data, while it
lasts: the analyst's name, institution, the purpose, the scope (data types,
organizations, states, species, years) and the dates. Your Administrators
are emailed when such a grant is approved, or when your data first load
into one. Only contributed datasets that are not under embargo are
included; your Private datasets appear to the analyst only as "Withheld".

## CSV export

**Download as CSV** exports one row per dataset, with what the panels show
about it, including:

| Column | Value |
|---|---|
| `contributed` | `true` when the dataset is contributed to the Evidence Warehouse (always for Public data and facility registers) |
| `embargo_until` | The embargo's end date, or empty |
| `warehouse_state` | `loaded`, `not_contributed`, `not_warehoused` (unvalidated files and harvested records), or why a contributed dataset is waiting: `embargoed`, `validation_failed`, `validation_pending`, `loading`, `load_failed` or `queued` |

## Freshness of the figures

The page shows the time it was generated, in UTC. Most figures are current
at that time. The exceptions are:

- The Warehouse panel, and the **In the Warehouse** and **Contributed,
  waiting** figures, can be up to 10 minutes old after changes made
  elsewhere. Contributing from the dashboard refreshes them at once.
- Page views are counted nightly, at 01:00 UTC.
- Downloads and page views cover the last 12 months.
- In an organization with more than 1,000 datasets, the file validation
  counts, **Needing attention** and the contribution lists cover the
  1,000 most recently changed datasets; the contribution figures still
  count every dataset. The page says when this applies.

A sysadmin can change the period and the dataset limit.

## Download channels

The **Channel** column of the downloads table uses these values:

| Channel | Download of |
|---|---|
| `filestore` | A file uploaded to the portal |
| `redirect` | A file linked from elsewhere |
| `datastore` | Table rows, through the DataStore API |
| `datastore_dump` | A whole DataStore table, exported as a file |
