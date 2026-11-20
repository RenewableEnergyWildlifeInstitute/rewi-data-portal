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

## Audit record

The portal's audit log records every membership change: requests and their
decisions, members added and removed, role changes, and invitations.
Sysadmins can read it for any organization.
