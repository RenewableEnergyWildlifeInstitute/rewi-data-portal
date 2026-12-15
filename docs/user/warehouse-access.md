# Access to the Evidence Warehouse

The Wildlife Evidence Warehouse holds the observations organizations
contribute to REWI, harmonised into one PostgreSQL database: camera-trap
deployments and observations, movement tracks, surveys, mortality searches,
the facilities they relate to, and more. Researchers outside those
organizations can ask REWI for read access for an analysis.

What you get, if REWI approves:

- a **database login** (`wha_<your user name>`), read-only, reached through
  an SSH tunnel with `psql`, DBeaver, R or Python, unless REWI gives you
  downloads only;
- **downloads**: a zip of the same data, one CSV per table, prepared on
  request;
- for **at most 12 months**. To continue after that, send a new request.

## Asking

1. Log in. Your account needs a confirmed email address.
2. Open **Warehouse access** on your user page (or go to
   `/warehouse-access/request`) and fill in the form: your name,
   institution and position, the purpose of the analysis, what data you
   need (species, states, years, technologies, data types), and until when.
3. Optionally paste your **SSH public key**, the one line from your `.pub`
   file (for example `~/.ssh/id_ed25519.pub`, starting with `ssh-ed25519`).
   Never paste a private key. Only REWI sysadmins see it; it is used to set
   up your tunnel account. You can also send it later.
4. Accept the [Warehouse access terms](../access-terms/warehouse.md) and send.

REWI sysadmins decide. You get an email either way; a refusal says why. A
request nobody decides within 60 days expires. You can withdraw a pending
request on your **Warehouse access** page.

## Setting your password

The approval email has a **one-time link** to set the password of your
database login. It works once, for 7 days. Choose at least 14 characters (a
passphrase of several words is good). REWI never sees or stores the
password itself, only a one-way verifier, and it is never emailed. A minute
later you get an email that the login is ready.

Forgot it, or the link expired? On your **Warehouse access** page, click
**Email me a new password link**. Earlier links stop working.

## Connecting through the tunnel

The database has no public address. The REWI maintainers set up an SSH
account for you (with the public key you sent) and tell you the database
address. Then, on your computer:

```sh
ssh -N -L 15432:<db-address>:5432 <tunnel-account>@data.rewi.org
```

and, in another window:

```sh
psql "postgresql://wha_yourname@localhost:15432/rewi_evidence"
```

DBeaver, R (`DBI` + `RPostgres`) or Python (`psycopg`) connect the same way,
to `localhost:15432`.

The login is read-only, allows two sessions at a time, and cancels a query
after 15 minutes (and a transaction left idle for 15 minutes). It stops
working at the end of your access.

## What you see

Your access has a **scope** that REWI sets when approving: data types,
organizations, states, species and years. Every table shows only the rows of
datasets in your scope that are:

- **contributed** to the Warehouse by their owners,
- **not under embargo**, and
- **loaded** at the moment (a dataset whose owner stops contributing
  disappears from your view at once).

Species are matched at dataset level: a dataset is in scope if its species
list includes one of yours, and then all its rows are visible (not only
those species). Years are matched on the dataset's time range; datasets
with no time range are left out when your scope has years.

Locations are precise (facility and observation coordinates), including
for confidential facilities in scope. Keep them confidential as the terms
require.

The main tables:

| Schema | What |
|---|---|
| `camtrap`, `movement`, `facility`, `operations`, `renewable_wildlife_obs` | The data, by domain; each row has `package_id` |
| `core` | `facility` (yours, plus the public reference facilities), `taxon`, `us_state`, `us_county`, `bcr`, `ecoregion_l3`; and the sites, sampling locations and species lists of REWI datasets: `rewi_site`, `sampling_location`, `sampling_location_habitat`, `sampling_location_management`, `sampling_location_group`, `package_taxon` (each row has `package_id`) |
| `effort` | Survey effort views |
| `literature` | Papers and their links; `v_ext_paper_dataset` links papers to datasets you can see |
| `mart` | The aggregate statistics the portal's dashboards show |
| `catalog` | `v_ext_package` (your datasets), `v_ext_organization`, `v_ext_citation`, `v_ext_paper` |

In the catalog views a **Private** dataset, or one of an organization that
keeps itself hidden, shows only a stable id and "Withheld" instead of its
title and name. You can still use and cite its rows by id.

Since December 2026, the sites, sampling locations and species lists of
REWI Observational datasets are in `core` rather than in
`renewable_wildlife_obs`: query `core.rewi_site` (was
`renewable_wildlife_obs.site`), `core.sampling_location*` (was
`renewable_wildlife_obs.sampling_location*`) and `core.package_taxon` (was
`renewable_wildlife_obs.taxon`). Surveys and observations stay in
`renewable_wildlife_obs`. Update saved queries that use the old names.

You cannot read the load history, the staging area, models, covariates or
other datasets' records.

## Citing

`catalog.v_ext_citation` (and `datasets.csv` in a download) gives, per
dataset: the dataset id (or "Withheld"), its title and organization, the
package type and version, the mapping version and the load date. Cite the
datasets you use as the terms require, with the portal address
`https://data.rewi.org/dataset/<id>`.

## Downloads

On your **Warehouse access** page, **Prepare download** builds a zip of your
scope's data: one CSV per table (geometries as WKT), `datasets.csv` for
citing, a README, and an Excel workbook when the data fit (about a million
rows per sheet at most). You get an email when it is ready; it can take a
few minutes. The download is for you only, is recorded, and is deleted when
your access ends. A download is limited to 200 MB of CSV; for more, use the
database login.

## When your access ends

You get a reminder 14 days before the end. At the end, or if REWI revokes
your access, the login is removed, open sessions end, and any prepared
download is deleted. Delete the Warehouse data you hold, as the terms
require. The organizations whose data your access covered were told who you
are, your institution and the purpose, and they see your access on their
dashboard while it lasts.
