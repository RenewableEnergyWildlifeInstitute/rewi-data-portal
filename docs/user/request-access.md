# Requesting access

The files of a Restricted Access dataset are shared on request. You ask the
organization that owns the dataset, and its Data Managers and
Administrators decide whether you may download the files, and for how
long. Apart from being listed as a member of the dataset's research
project (below), this is the only way for someone outside the organization
to download files that are not Public.

You do not need to request Public files, which every logged-in user can
download, and you cannot request Private ones, which you cannot see.
Members of the owning organization never need to ask.

A Public dataset marked "Embargoed until" a date is shared like a
Restricted Access one until that date: you can request access, and an
approved grant works at once. From 00:00 UTC on the date every logged-in
user can download the files without asking.

The people listed as members of a research project can download the files
of the project's Restricted Access and embargoed datasets without a
request. Being in a collaborating organization is not enough: you must be
listed on the project. Ask the project's lead organization if you should
be (see [Research projects and papers](projects-and-papers.md)).

## Sending a request

You must be logged in. If you are not, the dataset page shows **Log in to
download** in place of **Request access**. To request access:

1. Open the dataset, and select **Request access**.
2. In **Files**, choose **All files of this dataset**, or one file.
3. In **How will you use the data?**, describe your purpose. The owners
   decide on the basis of this answer.
4. If you want to, add a note in **Message to the owners (optional)**.
5. In **For how many days?**, enter the period you need. The default is 90
   days and the maximum is 365; a sysadmin can change both. The owners may
   grant a shorter period.
6. Select the check box that accepts the data-sharing terms: you will use
   the files only for the stated purpose, not share them further, and
   delete them when your access ends.
7. Select **Send request**. The organization's Data Managers and
   Administrators receive an email.

You can have one pending request per dataset at a time.

![The request-access form of a Restricted Access dataset](../assets/screenshots/request-access.png){ .screenshot }

## What happens next

The following diagram shows the states of a request, and of the grant that
an approval creates:

```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```

A request ends with one of these statuses:

| Status | What happens |
|---|---|
| **Approved** | You receive an email, and the dataset page shows the date your access ends. You can download at once, on the web and through the API. |
| **Denied** | You receive an email with the owners' note. |
| **Expired** | No one decided within 30 days. You receive an email. |
| **Withdrawn** | You withdrew the request. |

An approval gives you a *grant*, which lasts until its end date. You
receive an email 7 days before it ends. When the date passes, downloads
stop at once, and you must send a new request to continue. The owners can
also revoke a grant early, and you then receive an email.

The portal records every request, decision and download made under a
grant.

## Viewing your requests and grants

The **Data access** tab of your profile lists your access requests with
their status, and your grants with their end dates. To open it, select
**Logged in:** and your name, then **My profile**, then **Data access**.
To withdraw a pending request, select **Withdraw** next to it.
