# Access requests and grants

People outside your organization can ask for the files of its Restricted Access
datasets, and of its Public datasets under embargo, and its Data Managers
and Administrators decide. An approved
request becomes a *grant*: the right for one person to download one file,
or the whole dataset, until a date you set. Apart from a grant, a
non-member can download data that are not Public only if they are listed
in the **People** of the dataset's research project
([Tiers, contribution and embargo](tiers-and-aggregate-use.md#research-project-members)).
Private datasets do not accept requests.

The requester's side is described in
[Requesting access](../user/request-access.md). The diagram shows the states
of a request and of its grant.

```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```

## Grants

A grant holder can download the granted files from the web pages, through
the API and from the table preview. The holder does not become a member of
your organization, cannot see your Private data and cannot edit anything.
Each download they make is recorded with its grant.

A grant ends in one of two ways:

- It expires at the end of its last day, UTC, without anyone acting. The
  holder receives a reminder by email 7 days before.
- A Data Manager or Administrator revokes it. It ends at once, and the
  holder receives an email.

A holder who needs access for longer sends a new request.

## Deciding a request

Data Managers and Administrators receive an email for each new request. A
request that nobody decides within 30 days expires, and the requester is
told by email.

To decide a request:

1. Select the **Access requests** tab on the organization page, or
   **Open the access requests** on the organization dashboard.
2. Read the request: the dataset or file, who is asking and when, how many
   days they asked for, their **Intended use** and any **Message**.
3. If the request is for one file, choose under **Grant** between
   **This file only** and **The whole dataset**.
4. Under **Access until**, set the last day of access. The form suggests
   the period asked for. The date can be at most 365 days ahead.
5. Optionally, write a **Note to the requester**.
6. Select **Approve** or **Deny**.

The requester receives an email with your decision and your note. Earlier
requests are listed under the **Approved**, **Denied**, **Withdrawn** and
**Expired** tabs of the queue.

![The access-request queue, with the grant scope, end date and note, and the grants in force](../assets/screenshots/access-requests.png){ .screenshot }

## Revoking a grant

**Grants in force**, below the queue, lists the active grants with their
user, dataset, scope and end date. To end a grant at once, select
**Revoke** next to it. The holder receives an email.

## Audit record

The portal's audit log records every request, decision, revocation and
expiry. Members of your organization see a dataset's access decisions on
its **Governance** tab. Downloads by tier and channel are on the
[organization dashboard](org-dashboard.md).
