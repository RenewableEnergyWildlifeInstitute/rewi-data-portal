# Membership

Registered users cannot join an organization by themselves. They ask to
join and an Administrator decides, or an Administrator adds them directly.
Only Administrators and sysadmins can add, change or remove members. How
users ask to join is described in
[Getting started](../user/getting-started.md). The diagram shows the states
of a membership request.

```mermaid
--8<-- "docs/diagrams/membership-flow.mmd"
```

## Deciding membership requests

Every Administrator of the organization receives an email when someone asks
to join. The person asks to be a Viewer or a Data Manager. Nobody can ask to
be an Administrator.

To decide a request:

1. Select the **Membership requests** tab on the organization page, or
   **Open the membership requests** on the organization dashboard.
2. Read the request: the person's name and email address, their username,
   when their account was created, the role they asked for, the date and
   their message. Every account that registered itself has confirmed its
   email address. Be wary of an address that does not match the person's
   organization, or an account created minutes before the request.
3. Under **Role**, choose the role to give. It can differ from the role
   asked for.
4. Optionally, write a **Note to the requester**.
5. Select **Approve** or **Deny**.

The person receives an email with your decision and your note. If you
approved, they are a member at once.

The person can withdraw a request while it is pending. Requests do not
expire. Earlier requests are listed under the **Approved**, **Denied** and
**Withdrawn** tabs of the queue.

![The membership-request queue, with the role to give, the note and the decision buttons](../assets/screenshots/membership-requests.png){ .screenshot }

## Adding members directly

To add a registered user, or to invite someone who has no account:

1. On the organization page, select **Manage**, then **Members**, then
   **Add Member**.
2. Under **Existing User**, search for the person's user name. To invite
   someone instead, enter their email address under **New User**.
3. Choose a **Role**, and select **Add Member**. An invited person receives
   an email invitation.

## Changing or removing a member

On the **Members** page, select **Edit**, the wrench icon next to a member.
Choose a new **Role** and select **Update Member**. To remove a member,
select **Delete**, the cross icon, and confirm.

An Administrator cannot change their own role. Another Administrator or a
sysadmin must do it.

## Project join requests

People from other organizations can ask to join a project your
organization leads (**Request to join** on the project page). Every
Administrator of the lead organization gets an email. To decide:

1. On the project page, select **Join requests** in the **Collaborators**
   section. The number in brackets counts the pending requests.
2. Read the request: the person's name, email address, username, account
   age, the role they asked for and their message.
3. Choose the **Role** to give, optionally write a note, and select
   **Approve** or **Deny**.

Approving adds the person to the project's **People**. It does not make
them a member of your organization, but it lets them download the files
of the project's Restricted Access datasets and of its datasets under
embargo (see
[Research project members](tiers-and-aggregate-use.md#research-project-members)).

## Hidden organizations

A sysadmin can tick **Hidden organization** on an organization's edit
form. Only its members and sysadmins can then see it: it is left out of
the organization list, search and the project **Collaborators** list,
and its pages answer "not found" to everyone else. Everything it owns
must be Private, so it can only be hidden while it owns nothing public,
and its papers (always public) cannot be added. It cannot lead research
projects, because projects are never Private, and its datasets cannot join
projects. It can still contribute its datasets to the Evidence Warehouse.
Its members take part in
other organizations' projects with **Request to join**, which never names
their organization. Unticking the box makes the organization visible
again.

## Activity and audit record

The organization's **Activity Stream** shows **Member Added**, **Access
Granted** and **Access Denied** next to the dataset changes, and its
**Activity type** filter offers them. Only the organization's members and
sysadmins see these three; they never appear to anyone else, on the
acting Administrator's profile or on followers' dashboards.

The portal's audit log records every membership change: requests and their
decisions, members added and removed, role changes, and invitations, as
well as project join requests. Sysadmins can read it in the database
(`rewi_audit`); there is no page for it yet.
