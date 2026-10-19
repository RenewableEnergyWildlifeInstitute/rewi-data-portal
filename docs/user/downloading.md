# Downloading data

Downloading always needs an account (R2). Whether you may download a
particular file depends on the dataset's tier and on who you are:

| You are | PUBLIC | META-ONLY | PRIVATE |
|---|---|---|---|
| Not logged in | Redirected to log in | Redirected to log in | Not visible |
| Logged in, no relation to the owner | Download (R20) | Request access | Not visible |
| Holder of an active grant | Download | Download until the grant ends | Not visible |
| Holder of an expired or revoked grant | Download | Request again | Not visible |
| Viewer, Data Manager or Administrator of the owning organization | Download | Download | Download |
| Sysadmin | Download | Download | Download |

The same rule applies on every route to the data: the file download link,
external links, the table preview, the DataStore API (`datastore_search`
and `/datastore/dump/<id>`), validation reports (which contain cell values)
and the DCAT feed. Where you may not download, the portal shows the gated
`/download` link instead of the file's real address, so the address cannot
be copied from the page or from the API.

## From the dataset page

Open a file (a *resource*) and select **Download**. Tabular files you may
download also get a **preview** table. Nobody else sees the preview.

![A META-ONLY dataset seen by a logged-in user without a grant: the files are listed, the download is replaced by the request button](../assets/screenshots/dataset-meta-only.png){ .screenshot }

## With the API

Send your API token (see [Getting started](getting-started.md#api-tokens)):

```sh
# Metadata, including the resource URLs you may use
curl -H "Authorization: $CKAN_TOKEN" \
  "https://<portal>/api/3/action/package_show?id=<dataset-name>"

# Rows of a tabular file that was loaded into the DataStore
curl -H "Authorization: $CKAN_TOKEN" \
  "https://<portal>/api/3/action/datastore_search?resource_id=<id>&limit=100"
```

Free SQL against the DataStore (`datastore_search_sql`) is switched off,
because it could join across tables and get around the tier rules.

## Large and linked files

- Uploaded files can be up to 1 GB each (`ckan.max_resource_size`).
- Camera-trap **media** (photos and videos) are not hosted. A Camtrap DP
  `media` table links to wherever the uploader keeps them.
- Files of META-ONLY and PRIVATE datasets must be uploaded: an external link
  could not be gated. PUBLIC datasets may link to external files. Following
  such a link is counted as a download and redirects you to the source.

## What the owners see

Owners see download counts per month, by tier and by channel, and the
number of distinct people who downloaded. They do not see a list of
names. The counts are part of the organization dashboard (R23).
