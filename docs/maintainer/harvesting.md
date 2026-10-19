# Harvesting

The portal harvests metadata from other catalogs using DCAT (R14), with
ckanext-harvest 1.6.3 and ckanext-dcat 2.4.4.

```mermaid
--8<-- "docs/diagrams/harvest-flow.mmd"
```

## Adding a source

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini \
  rewi-dcat add-source https://data.example.gov/data.json "Example agency" \
  --type dcat_json --frequency WEEKLY
```

| Option | Values |
|---|---|
| `--type` | `dcat_rdf` (DCAT-AP or DCAT-US 3 in RDF; the default) or `dcat_json` (DCAT-US 1.1 `data.json`) |
| `--frequency` | `MANUAL`, `MONTHLY`, `WEEKLY` (default), `BIWEEKLY`, `DAILY`, `ALWAYS` |
| `--rdf-format` | Force `turtle`, `xml`, `json-ld` and so on, for `dcat_rdf` sources that send a wrong `Content-Type` |

The command creates the harvest source **and** its owning organization,
"Harvested – *title*". Every source has its own organization, so its
records are easy to find, and to remove together.

`ckan-cron` runs `ckan harvester run` every 15 minutes, which starts the jobs
that are due. To start one now:

```sh
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini harvester job <source-name>
# or in the foreground, with output, for testing a new source:
deploy/bin/compose.sh exec ckan ckan -c /srv/app/ckan.ini harvester run-test <source-name>
```

Sources can also be managed in the web interface at `/harvest`, as a
sysadmin.

## What harvested records look like

`rewi_dcat`'s harvester hooks set, on every harvested record:

- `rewi_access_tier = public`. Only metadata is republished, never the
  source's data;
- `rewi_package_type = unvalidated`, so the R9 warning appears with
  "Harvested from *source*". The unvalidated acknowledgement is not
  required for harvested records;
- `rewi_harvest_source`;
- `rewi_states` from `dct:spatial`, and species names from the keywords
  into `rewi_taxa`;
- defaults for the other required fields (no research project is needed).

**Licences.** Harvested records keep the **source's licence**. The CC BY
rule applies only to data uploaded here. A record whose source gives no
licence gets `rewi.dcat.harvest.default_license` (`notspecified`).

**Locations** are kept exact (`rewi.dcat.harvest.location_precision =
exact`), because they are already public at the source.

Harvested resources are links only. They are never downloaded, validated
or loaded into the Warehouse (R10). Loading remote data into the validation
pipeline is planned as phase 2, and not in v1.

## Crosswalk and de-duplication

Identifiers from harvested records (DOI, `dct:identifier`, harvest GUID) are
stored in `lineage.external_identifier`. The `rewi_crosswalk_show` action
lists harvested records that match a local dataset or paper. The field
mapping between REWI, DCAT-US 3, DCAT-AP 3 and schema.org is in the
[DCAT crosswalk](../developer/dcat-crosswalk.md).

## Limits and safety

- Remote catalogs larger than 50 MB are refused
  (`ckanext.dcat.max_file_size`).
- The harvest queues live in Redis **db 1**, so `ckan jobs clear` can never
  drop harvest messages.
- To remove a source and all its records: `ckan harvester clearsource
  <source-name>`, then delete the source and its organization.
