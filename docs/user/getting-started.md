# Getting started

This page explains what an account lets you do, how to create one, how to
join an organization, and how to create a token for the API.

## Accounts and organizations

You can search the portal without an account, but you need one to
download files. To publish data, you also need a role in an organization:

| You are | You can |
|---|---|
| Not logged in | Search, and read the descriptions of PUBLIC and Restricted Access datasets, projects and papers. See the portal statistics and the coverage map. |
| Logged in | Also download PUBLIC files, request access to Restricted Access files, use the logged-in dashboard and the apps, and ask to join an organization. |
| A member of an organization | Also read and download all of the organization's data. Data Managers and Administrators can publish data. |

[Roles and permissions](../admin/roles.md) describes the three roles:
Viewer, Data Manager and Administrator. Organizations are flat: there are
no sub-organizations, and membership of one organization gives you nothing
in another.

## Creating an account

Anyone can create an account. To create one:

1. Select **Register** at the top right of any page. On a phone or tablet,
   open the menu first.
2. Enter a **Username**, your **Full Name**, your **Email** and a
   **Password**, and repeat the password in **Confirm**. A user name can
   contain lower-case letters, digits, `-` and `_`.
3. If a captcha is shown, complete it.
4. Select **Create Account**. The portal emails you an activation link.
5. Open the link in the email. It confirms your address and activates the
   account; then log in. The link works once and expires after 48 hours.

You cannot log in until you have opened the link. If the email does not
arrive, check your spam folder, then select **Didn't get the email?** on
the login page and enter your address to get a new link. Accounts that an
Administrator invites or a sysadmin creates are not asked to confirm.

When you are logged in, the top right of every page shows **Logged in:**
and your name. Select it for **Dashboard**, **My profile**, **Profile
settings** and **Log out**. After you log out, the portal returns you to
the home page after three seconds.

You can create an account only through this form, not through the API.
Only you and the sysadmins can see your profile details.

![The registration form](../assets/screenshots/register.png){ .screenshot }

## Joining an organization

You cannot add yourself to an organization. You ask to join, and an
Administrator of the organization decides. To ask to join:

1. Log in, and open the organization's page. You can reach it from the
   breadcrumb at the top of any of its datasets.
2. Select **Request membership**.
3. In **Role you are asking for**, choose **Viewer** or **Data Manager**.
   Only an Administrator can make someone an Administrator.
4. In **Message to the Administrators**, say who you are and why you want
   to join.
5. Select **Send request**. The Administrators receive an email, and the
   organization's page shows **Membership requested**.

The request gives you no access on its own. You become a member when an
Administrator approves it and chooses your role. You receive an email with
the decision. To withdraw a pending request, open the **Data access** tab
of your profile and select **Withdraw**.

## Creating an API token

A script uses the API with a token, which acts as you. The API applies
the same access rules as the web pages. To create a token:

1. Select **Logged in:** and your name, then **My profile**.
2. Open the **API Tokens** tab, and create a token. The portal shows the
   token only once, so copy it.
3. Send the token in the `Authorization` header of each request:

    ```sh
    curl -H "Authorization: $CKAN_TOKEN" \
      "https://<portal>/api/3/action/package_search?q=pronghorn"
    ```
