# Access requests and grants

People outside your organization can ask for the files of your
**META-ONLY** datasets (R21). Your Data Managers and Administrators decide.
An approved request becomes a **grant**: time-limited download rights for
one person, to the whole dataset or to one file.

This is the only way a non-member can download non-PUBLIC data. PRIVATE
datasets take no requests.

```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```

## Deciding a request

You get an email for each new request. Open the queue from the dashboard
(**Open the access requests**) or at `/organization/<name>/access-requests`.

Each request shows who is asking, when, the **intended use**, their message
and how many days they asked for. To decide:

1. **Grant**: *This file only* or *The whole dataset*.
2. **Access until**: a date. The form suggests the requested period, and
   you cannot go beyond 365 days (`rewi.access.max_grant_days`).
3. **Note to the requester** (optional). It is sent with the decision.
4. Select **Approve** or **Deny**.

The requester is emailed either way. Requests nobody decides expire after
30 days.

![The access-request queue with the grant scope, end date and note](../assets/screenshots/access-requests.png){ .screenshot }

## Grants in force

Below the queue, **Grants in force** lists every active grant: the user,
the dataset, the scope and the end date. Select **Revoke** to end a grant
at once.

Grants end on their date without anyone doing anything: every download
checks the date. The grantee is reminded 7 days before the end. To extend a
grant, they send a new request.

## What a grantee can and cannot do

A grantee can download the granted files from the web, through the API and
from the table preview, for as long as the grant runs. They do **not**
become a member of your organization. They cannot see your PRIVATE data and
cannot edit anything. Each download they make is recorded with its grant.

## The record

Every request, decision, revocation and expiry is written to the audit log.
The dataset's **Governance** tab shows the access decisions to members of
your organization. Download counts per month by tier, and by channel
(file, external link, DataStore API, DataStore dump), are on the
[organization dashboard](org-dashboard.md).
