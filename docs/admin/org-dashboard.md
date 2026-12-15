# Organization dashboard

The organization dashboard shows the state of your organization's data and
how often it is used. Members of the organization, in any role, and
sysadmins can open it. Nobody else can. To open it, select the
**Dashboard** tab on the organization page, the second tab after **About**.

![The organization dashboard, with its Datasets (1), Wildlife Evidence Warehouse (2), Requests and grants (3) and Downloads (4) panels outlined](../assets/screenshots/org-dashboard.png){ .screenshot }

## Panels

| Panel | What it shows |
|---|---|
| **Datasets** | Datasets by access tier and by package type, package and file validation results, and **Needing attention**: every dataset that failed validation, linked to its report |
| **Wildlife Evidence Warehouse** | **Latest load per dataset**, with each load's status, rows and warnings, the rows in each Warehouse table, and **Facility keys to review** |
| **Requests and grants** | Pending access and membership requests, linked to their queues, and the active grants with their end dates |
| **Downloads** | The number of distinct people who downloaded, downloads per month by tier and channel, and the most downloaded files |
| **Page views** | Dataset page views per month, and the most viewed datasets |
| **Recent activity** | The organization's latest changes |

A failed Warehouse load leaves the previous successful load in place.
[Facility review](facility-review.md) explains the facility keys.

Viewers do not see the **Requests and grants** panel, and only
Administrators see the pending membership requests in it. The dashboard
never shows who downloaded.

If some of your valid datasets are not contributed to the Evidence
Warehouse, a notice above the panels counts and lists them, with a
**Contribute** button for each; it covers Restricted Access and Private
datasets alike. The dashboard also lists your embargoed datasets with their
end dates, and the outside researchers REWI has given Warehouse access that
covers your data. See
[Tiers, contribution and embargo](tiers-and-aggregate-use.md).

!!! warning "Not yet in the portal"
    Until the agreed changes of 2026-12-14 are released, the notice lists only
    Restricted Access datasets that do not allow aggregate use, and the
    embargo and Warehouse-access lists are not shown.

**Download as CSV** exports one row per dataset, with what the panels show
about it.

## Freshness of the figures

The page shows the time it was generated, in UTC. Most figures are current
at that time. The exceptions are:

- The Warehouse panel can be up to 10 minutes old.
- Page views are counted nightly, at 01:00 UTC.
- Downloads and page views cover the last 12 months.
- In an organization with more than 1,000 datasets, the file validation
  counts, **Needing attention** and the contribution notice cover the
  1,000 most recently changed datasets. The page says when this applies.

A sysadmin can change the period and the dataset limit.

## Download channels

The **Channel** column of the downloads table uses these values:

| Channel | Download of |
|---|---|
| `filestore` | A file uploaded to the portal |
| `redirect` | A file linked from elsewhere |
| `datastore` | Table rows, through the DataStore API |
| `datastore_dump` | A whole DataStore table, exported as a file |
