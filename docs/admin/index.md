# Organization Administrators and Data Managers

This section is for the people who run an organization on the portal: its
**Administrators**, who manage members, and its **Data Managers**, who
publish data and decide who may download it.

An organization is created by a portal sysadmin. Organizations are flat:
there are no parent or child organizations (R28). Every dataset, project
and paper belongs to exactly one organization.

| Task | Who | Read |
|---|---|---|
| Know who can do what | everyone | [Roles and permissions](roles.md) |
| Approve or deny people who ask to join; add and remove members | Administrators | [Membership](membership.md) |
| Decide META-ONLY access requests; revoke grants | Data Managers, Administrators | [Access requests and grants](access-requests.md) |
| Follow validation, Warehouse loads, downloads and page views | all members | [Organization dashboard](org-dashboard.md) |
| Choose and change tiers; opt in to aggregate use | Data Managers, Administrators | [Tiers and aggregate use](tiers-and-aggregate-use.md) |
| Fix facility codes the Warehouse could not match | Data Managers, Administrators | [Facility review](facility-review.md) |
| Publish data | Data Managers, Administrators | [Uploading data](../user/uploading.md) |

## From upload to the Warehouse

```mermaid
--8<-- "docs/diagrams/upload-swimlane.mmd"
```

![The organization dashboard of the demo organization Alpha Energy](../assets/screenshots/org-dashboard.png){ .screenshot }
