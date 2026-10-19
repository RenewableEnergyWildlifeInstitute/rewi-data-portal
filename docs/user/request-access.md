# Requesting access to META-ONLY data

The files of a META-ONLY dataset are released by its owners, one person at
a time and for a limited period (R21). This is the only way a person outside
the owning organization can download non-public files.

## Sending a request

1. Log in. Anonymous visitors see **Log in to download** instead.
2. Open the dataset and select **Request access to the files**. The form is
   at `/dataset/<name>/request-access`.
3. Fill in the form:
    - **Files**: *All files of this dataset*, or one file.
    - **How will you use the data?** (required) The owners decide based on
      this.
    - **Message to the owners** (optional).
    - **For how many days?** The default is 90 days
      (`rewi.access.default_grant_days`) and the maximum is 365
      (`rewi.access.max_grant_days`). The owners may grant a shorter period.
    - Tick the data-sharing terms: you will use the files only for the
      purpose you stated, not share them further, and delete them when
      access ends.
4. Select **Send request**. The organization's Administrators and Data
   Managers get an email.

You can have one pending request per dataset at a time. You cannot request
access to PUBLIC data, because it is already downloadable. You cannot
request PRIVATE data either, because you cannot see it. Members of the
owning organization never need to ask.

![The request-access form for a META-ONLY dataset](../assets/screenshots/request-access.png){ .screenshot }

## What happens next

```mermaid
--8<-- "docs/diagrams/request-state.mmd"
```

- **Approved.** You get an email, and the dataset page says *You have been
  granted access to these files until* (date). Downloads work at once, from
  the web and through the API.
- **Denied.** You get an email with the owners' note.
- **No decision within 30 days.** The request expires
  (`rewi.access.request_expiry_days`).
- **Withdrawn.** You can withdraw a pending request at any time.
- **Grant ending.** You get a reminder 7 days before a grant ends
  (`rewi.access.reminder_days`). When the date passes, downloads stop.
  The check happens on every download, so it never waits for a nightly job.
  To keep access, send a new request.
- **Revoked.** The owners can end a grant early.

Every step, including each download made under a grant, is recorded for the
owners' governance trail.

## Your requests and grants

`/user/<your-name>/access` lists your requests with their status, and your
grants with their expiry dates.
