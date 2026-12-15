# Downloading data

This page explains who can download the files of a dataset, and how to
download them on the web and through the API. Downloading always needs an
account.

## Who can download

Whether you can download a file depends on the dataset's tier and on your
relation to the organization that owns it:

| You are | Public | Restricted Access | Private |
|---|---|---|---|
| Not logged in | Asked to log in | Asked to log in | Not visible |
| Logged in, with no relation to the owner | Download | [Request access](request-access.md) | Not visible |
| Holder of an active grant | Download | Download until the grant ends | Not visible |
| Holder of an expired or revoked grant | Download | Request again | Not visible |
| Listed in the **People** of the dataset's research project | Download | Download | Not possible: Private datasets cannot join projects |
| Viewer, Data Manager or Administrator of the owning organization | Download | Download | Download |
| Sysadmin | Download | Download | Download |

A dataset marked "Embargoed until" a date is shared like a Restricted
Access one until then, even if it is Public: you can
[request access](request-access.md), and the owning organization, people
it grants access and the listed members of its research project can
download it.

The same rules apply to every way of reaching the data:

- the download link of a file, and links to files on other sites
- the table preview
- the DataStore API
- validation reports, because they contain cell values
- the DCAT catalog feed

If you may not download a file, pages and API results show the portal's
own download link in place of the file's address. That link checks your
access every time, so the real address cannot be copied.

## Downloading from the dataset page

On the dataset page, select a file in the list of files, and then select
**Download**. If you can download a tabular file, its page also shows a
preview table. People who cannot download the file do not see the preview.

![A Restricted Access dataset seen by a logged-in user without a grant: the access notice and request button (1), and the list of files (2)](../assets/screenshots/dataset-meta-only.png){ .screenshot }

## Downloading with the API

Send your [API token](getting-started.md#creating-an-api-token) with each
request:

```sh
# The dataset's description, with the addresses of the files you may download
curl -H "Authorization: $CKAN_TOKEN" \
  "https://<portal>/api/3/action/package_show?id=<dataset-name>"

# The first 100 rows of a tabular file
curl -H "Authorization: $CKAN_TOKEN" \
  "https://<portal>/api/3/action/datastore_search?resource_id=<file-id>&limit=100"
```

The `id` of each file is in the result of `package_show`. Rows are
available for the tabular files that the portal has loaded into its
DataStore. SQL queries with `datastore_search_sql` are switched off,
because a query could join tables and get around the tier rules.

## Files stored elsewhere

Not every file is stored on the portal:

- The portal does not store camera-trap photos and videos. The `media`
  table of a Camtrap DP dataset links to wherever the uploader keeps them.
- A Public dataset may link to a file on another site. Following the link
  counts as a download and takes you to the source.
- A Restricted Access or Private dataset cannot link to files on other sites,
  because the portal could not control access to them.

## Download statistics

The portal records every download. The owning organization's dashboard
shows the downloads per month, by tier and by channel, and the number of
distinct people who downloaded. It does not list who downloaded.
