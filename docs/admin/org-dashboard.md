# Organization dashboard

Every member of an organization, in any role, can open its dashboard at
`/organization/<name>/dashboard` (R23). Sysadmins can open every
organization's dashboard. Nobody else can.

![The organization dashboard: data contributions, validation, Warehouse loads, requests and downloads](../assets/screenshots/org-dashboard.png){ .screenshot }

## What it shows

**Data contributions**

- Datasets by access tier and by package type.
- Resource validation (files) and package validation, with **Needing
  attention**: every failing dataset, linked to its report.

**Wildlife Evidence Warehouse**

- **Latest load per dataset**: when each dataset was loaded, from which
  version, and how many rows went into each table.
- **Recent loads**, including failed ones with their warnings. A failed
  load leaves the previous good load in place.
- **Facility keys to review**: facility references the Warehouse could not
  match. See [Facility review](facility-review.md).

**Requests and grants**

- Pending membership requests (Administrators act on them) and pending
  access requests, with links to the queues.
- Active download grants and their end dates.

**Use of your data**

- Downloads per month by access tier and by channel: file download,
  external link, DataStore API, DataStore dump.
- The most downloaded files.
- The number of distinct people who downloaded. Names are not shown to
  Viewers.
- Dataset page views per month and the most viewed datasets. Page views are
  counted nightly.
- Recent activity.

**Aggregate use.** If some of your META-ONLY or PRIVATE datasets do not
allow aggregate use, the dashboard says so and suggests allowing it. See
[Tiers and aggregate use](tiers-and-aggregate-use.md).

**Download as CSV** exports the tables shown.

## How fresh is it?

- Validation and request counts are live.
- Warehouse load status is live.
- Download counts are live. Page views are updated nightly at 01:00 UTC.
- The dashboard covers the last 12 months (`rewi.insights.dashboard_months`)
  and the 1,000 most recently changed datasets
  (`rewi.insights.dashboard_max_datasets`). The page says when that limit
  applies.
