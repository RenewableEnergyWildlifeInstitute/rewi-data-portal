# Membership

Registered users **cannot join an organization themselves** (R26). There is
no join button. People either ask to join and an Administrator decides, or
an Administrator adds them directly (R18, R27).

```mermaid
--8<-- "docs/diagrams/membership-flow.mmd"
```

## The request queue

When someone asks to join at `/organization/<name>/request-membership`,
every Administrator of the organization gets an email. Open the queue from
the organization page (**Membership requests**), from the dashboard's
*Pending membership requests* box, or directly at
`/organization/<name>/membership-requests`.

Each request shows the person, their message and the role they asked for:
**Viewer** or **Data Manager**. Nobody can ask to be made an Administrator.

- **Approve.** Choose the role to give, which can differ from the one asked
  for, and approve. The person is added at once and gets an email.
- **Deny.** Add a note if you like. The person gets an email.

The person can withdraw a pending request. Decided requests stay listed for
the record.

![The membership-request queue](../assets/screenshots/membership-requests.png){ .screenshot }

## Adding members directly

On the organization page, select **Manage** → **Members** → **Add Member**.

- **Existing user**: search for their user name.
- **New user**: enter their email address to send an invitation.

Choose the role and save. Change a role or remove a member from the same
page.

Only Administrators and sysadmins can do this. Data Managers and Viewers
cannot.

## The record

Every membership change is written to the portal's audit log (R12): the
request, its approval or denial, members added, removed or given a new
role, and invitations. Sysadmins can read the log for any organization.
