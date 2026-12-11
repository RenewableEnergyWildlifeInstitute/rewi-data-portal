# Harvesting

The portal harvests metadata from other catalogs with DCAT, using
ckanext-harvest 1.6.3 and ckanext-dcat 2.4.4. This page describes how
harvesting runs, what harvested records look like, and how to add, run and
remove a harvest source.

## How harvesting works

Every 15 minutes, `ckan-cron` runs `ckan harvester run`, which starts the
harvest jobs that are due. The `harvest-gather` and `harvest-fetch`
consumers do the work through queues in Redis db 1. The harvester then
sets the portal's fields on each record, as the next section describes.

```mermaid
--8<-- "docs/diagrams/harvest-flow.mmd"
```

Every source has its own organization, named `Harvested – <title>`. Its
records are therefore easy to find, and to remove together.

Harvested resources are links only. The portal never downloads, validates
or loads them into the Warehouse.

## Harvested records

`rewi_dcat`'s harvester sets these values on every harvested record:

| Field | Value |
|---|---|
| `rewi_access_tier` | `public`. The portal republishes only the metadata, never the source's data. |
| `rewi_package_type` | `unvalidated`, so the record shows the unvalidated-data warning, with **Harvested from** and the source. Harvested records do not need the unvalidated acknowledgement. |
| `rewi_harvest_source` | The harvest source |
| `rewi_states` | The states from `dct:spatial` |
| `rewi_taxa` | Species names from the keywords |
| Licence | The source's licence. The tier licence rule (PUBLIC is CC BY-SA 4.0) applies only to data uploaded to the portal. A record whose source gives no licence gets `rewi.dcat.harvest.default_license`, which is `notspecified`. |
| Locations | Exact, because they are already public at the source. `rewi.dcat.harvest.location_precision` is `exact`. |
| Other required fields | Defaults. A harvested record needs no research project. |

The portal stores the identifiers of harvested records, such as the DOI,
`dct:identifier` and the harvest GUID, in `lineage.external_identifier`.
The `rewi_crosswalk_show` action lists the harvested records that match a
local dataset or paper. The [DCAT crosswalk](../developer/dcat-crosswalk.md)
maps the fields between REWI, DCAT-US 3, DCAT-AP 3 and schema.org.

## Adding a source

To add a harvest source, run `rewi-dcat add-source` with the catalog's URL
and a title:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini \
  rewi-dcat add-source https://data.example.gov/data.json "Example agency" \
  --type dcat_json --frequency WEEKLY
```

The command creates the harvest source and its organization. A sysadmin
can also manage sources in the web interface at `/harvest`.

| Option | Values |
|---|---|
| `--type` | `dcat_rdf` for DCAT-AP or DCAT-US 3 in RDF, the default. `dcat_json` for a DCAT-US 1.1 `data.json`. |
| `--frequency` | `MANUAL`, `MONTHLY`, `WEEKLY`, `BIWEEKLY`, `DAILY` or `ALWAYS`. The default is `WEEKLY`. |
| `--rdf-format` | `turtle`, `xml`, `json-ld` and so on. Use it for a `dcat_rdf` source that sends a wrong `Content-Type`. |

## Running a harvest now

To start a source's harvest job now instead of at its next due time:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini harvester job <source-name>
```

To test a new source, run the harvest in the foreground, with its output:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini harvester run-test <source-name>
```

## Removing a source

To remove a source and all its records:

1. Clear the source's records:

    ```sh
    deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini harvester clearsource <source-name>
    ```

2. Delete the source and its organization.

## Limits

The harvester works within these limits:

- It refuses remote catalogs larger than 50 MB. The setting is
  `ckanext.dcat.max_file_size`.
- The harvest queues are in Redis db 1, so `ckan jobs clear` can never
  drop harvest messages.
