# Organization Administrators and Data Managers

This section is for the people who run an organization on the portal. Its
Data Managers publish its data and decide who outside the organization may
download it. Its Administrators can do the same, and also manage the
members.

Only a sysadmin can create an organization. Organizations are flat: no
organization can be placed inside another. Every dataset, project and paper
belongs to exactly one organization.

| Page | What it covers |
|---|---|
| [Roles and permissions](roles.md) | The three roles, and what each role and each kind of outside user may do |
| [Membership](membership.md) | Deciding requests to join, and adding, changing and removing members |
| [Access requests and grants](access-requests.md) | Deciding requests for Restricted Access files, and revoking grants |
| [Organization dashboard](org-dashboard.md) | Validation, Evidence Warehouse contribution and embargoes, Warehouse loads, requests, grants, outside analysts' Warehouse access, downloads and page views |
| [Tiers, contribution and embargo](tiers-and-aggregate-use.md) | Setting and changing a dataset's tier, contributing it to the Evidence Warehouse, and embargoes |
| [Facility review](facility-review.md) | Fixing facility codes that the Warehouse could not match |
| [Warehouse access for outside analysts](warehouse-access.md) | For REWI sysadmins: deciding outside researchers' requests for Evidence Warehouse access, and revoking it |

Publishing data is described in [Uploading data](../user/uploading.md), in
the Users section.

## From upload to the Warehouse

The diagram follows a dataset from upload to the Warehouse. The portal
validates each file and then the whole package, and loads a dataset that
passes into the Warehouse if it is contributed and not under embargo. If either step fails, the previous successful
load stays in place.

```mermaid
--8<-- "docs/diagrams/upload-swimlane.mmd"
```

The [organization dashboard](org-dashboard.md) shows the outcome for each
of your datasets.

![The organization dashboard of the demo organization Alpha Energy](../assets/screenshots/org-dashboard.png){ .screenshot }
