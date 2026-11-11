---
title: About and Portal FAQ
order: 1
---
The **REWI Wildlife Data Portal** is the Renewable Energy Wildlife Institute's
shared home for research data on how wildlife and renewable energy interact:
camera-trap surveys, animal movement tracks, survey effort, facility
characteristics and operations, and the papers published from them.

## What you can do here

- **Search** datasets, research projects and papers together from the search
  bar. Descriptions (metadata) of public and metadata-only datasets are open
  to everyone, without an account.
- **Sign up** for a free account to download public data.
- **Request access** to metadata-only datasets. The owning organization
  decides, and may grant a time-limited download.
- **Join an organization** by sending a membership request. An organization
  administrator decides; nobody can join an organization on their own.
- **Publish data** as a member of an organization (Data Manager or
  Administrator). Uploads are checked against the data-package type you
  choose, such as Camtrap DP 1.0.2.
- **Explore** coverage maps and summary statistics, and, once logged in, the
  state and species dashboards and the solar facility camera-trap simulator.

## Research projects

A research project connects the people, organizations, datasets and papers of
one study. Each dataset belongs to a project; papers link to the projects and
datasets they report on.

## Validated and unvalidated data

Data published as a REWI data-package type is validated when it is uploaded
or changed, and validated data is added to the **Wildlife Evidence
Warehouse**, where it can be combined across studies. Other files are welcome
too, but are marked **unvalidated**: they are stored as files only and are
never added to the Warehouse.

## Frequently asked questions

Select a question to show its answer.

### Do I need an account to use the portal?

No, not to look around. Anyone can search and read the descriptions of
public and metadata-only datasets, projects and papers, and see the
coverage map and statistics. You need a free account to download files,
request access, use the logged-in dashboards and apps, or join an
organization. Select **Register** at the top right to create one. See
[Getting started](/docs/user/getting-started/).

### How do I download data?

Log in, open the dataset and select a file, then select **Download**.
Public files can be downloaded by every logged-in user. Scripts can
download through the API with your own API token, under the same rules.
See [Downloading data](/docs/user/downloading/).

### Why can't I download a dataset I can see?

Its owner made it **META-ONLY**: everyone can read its description, but
the files are shared on request. Select **Request access**, say how you
will use the data and for how long. The owning organization decides, and
an approval gives you access until a set date, 90 days by default. See
[Requesting access](/docs/user/request-access/).

### Who can see the data I share?

You choose a tier for each dataset. **PUBLIC** files can be downloaded by
every logged-in user under CC BY 4.0. **META-ONLY**, the default, shows
the description to everyone but keeps the files with your organization
unless you grant access. **PRIVATE** datasets are visible only to your
organization. Exact locations are shown only for PUBLIC data, and only if
you allow it. See [Data sharing tiers](/pages/tiers).

### How do I share my own data?

Your organization's Data Managers and Administrators publish data. If you
are not in an organization yet, open its page and select **Request
membership**; an Administrator decides. Then select **Contribute data** in
the header to open the Create Dataset form. See
[Uploading data](/docs/user/uploading/).

### Does my data have to be in a particular format?

No, but formats the portal knows are worth more. Data in one of the REWI
data-package types, such as Camtrap DP 1.0.2 for camera traps, is checked
on upload and added to the Wildlife Evidence Warehouse, where it counts
towards the dashboards and models. Anything else, such as reports or
spreadsheets in your own layout, can be stored as **unvalidated** files.
The [Data package types](/package-types) page has the fields and an
example of each type.

### Can I use the data from my own scripts?

Yes. Every page is also available through the CKAN API, and the catalog is
published as DCAT. Create a token under **My profile**, **API Tokens**,
and send it with each request. See
[Getting started](/docs/user/getting-started/#creating-an-api-token).

The API follows the same rules as the website. With your token you can
download:

- your own data: everything held by the organizations you belong to,
  including private datasets;
- public data;
- metadata-only datasets you have been granted access to, while the grant
  is active.

Without a token you can search and read the descriptions of public and
metadata-only datasets, but not download files.

## More

- [Data sharing tiers](/pages/tiers): who can see and download what.
- [Documentation](/docs/): guides for users, organization administrators,
  maintainers and developers.
- [API](/api/3/action/package_search): every page here is also available
  through the CKAN API; catalog metadata is published as DCAT at
  [/catalog.ttl](/catalog.ttl).
- [Contact REWI](https://rewi.org/contact-us/).
