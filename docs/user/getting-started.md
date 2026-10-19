# Getting started

## Create an account (R17)

Anyone can register:

1. Select **Log in** at the top right, then **Register**, or go straight
   to `/user/register`.
2. Enter a user name (lower-case letters, digits, `-` and `_`), your full
   name, an email address and a password. Complete the captcha if one is
   shown.
3. Select **Create account**. You are logged in at once.

Accounts can only be created through this form. The API cannot create
accounts for anonymous callers (`ckan.auth.create_user_via_api = false`).
Your profile details are visible only to you and the sysadmins
(`ckan.auth.public_user_details = false`).

![The registration form](../assets/screenshots/register.png){ .screenshot }

## What an account gives you

A new account belongs to **no organization**. With it you can:

- download every PUBLIC file (R20);
- request time-limited access to META-ONLY files (R21), as described in
  [Requesting access](request-access.md);
- use the logged-in dashboards at **Explore** → **Insights** and the apps
  at `/apps`;
- ask to join an organization.

You cannot upload data until an organization Administrator adds you to
their organization (R19).

## Joining an organization (R18, R26, R27)

You cannot join an organization yourself. Ask to join instead:

1. Open the organization's page (**Datasets** → an organization, or
   `/organization/<name>`).
2. Select **Request membership**. The form is at
   `/organization/<name>/request-membership`.
3. Say who you are and why you want to join, and pick the role you are
   asking for: **Viewer** or **Data Manager**. Only an existing
   Administrator can make someone an Administrator.
4. Send the request. The organization's Administrators get an email.

A request gives you nothing on its own. You become a member only when an
Administrator approves it, and they choose your role when they do. You can
withdraw a pending request from the same page. Organizations are flat:
there are no sub-organizations, and membership of one never implies another
(R28).

## API tokens

To use the API (for example from R or Python), create a token under your
user page → **API Tokens** and send it in the `Authorization` header. The
same access rules apply to the API as to the web pages:

```sh
curl -H "Authorization: $CKAN_TOKEN" \
  "https://<portal>/api/3/action/package_search?q=pronghorn"
```
