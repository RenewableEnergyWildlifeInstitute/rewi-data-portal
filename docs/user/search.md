# Searching

This page explains how to find datasets, research projects and papers, how
to narrow the results, and how to search through the API.

## Unified search

The search box on the home page and the search field in the header open the
**Search** page, `/search`. On a phone the header's field is at the top of
the menu. It searches datasets, projects and papers
together and ranks them by relevance. A badge on each result shows its
kind:

| Badge | Record | Address |
|---|---|---|
| **DATASET** | Data files and their description | `/dataset/<name>` |
| **PROJECT** | A research project, which links people, datasets and papers | `/project/<name>` |
| **PAPER** | A published paper, with its DOI, authors and linked data | `/paper/<name>` |

Each result also shows its [access tier](tiers.md). A dataset that is
being validated, failed validation or is unvalidated also has a
validation badge.

You see only the records you are allowed to see. A PRIVATE dataset appears
only to members of the owning organization and to sysadmins, and the
portal does not tell anyone else that it exists.

The **Projects**, **Datasets** and **Papers** entries under **Search** in the header each
list one kind of record; **Organizations** lists the organizations that share data.

![Search results, with the type tabs (1), the filters (2), and the type and tier badges (3)](../assets/screenshots/search.png){ .screenshot }

## Narrowing the results

You can narrow and order the results in these ways:

- The tabs **All**, **Datasets**, **Projects** and **Papers** limit the
  list to one kind of record.
- The filters on the left limit the list by **Type**, **Organizations**,
  **Access**, **Data package type**, **Validation**, **Research projects**,
  **Taxa**, **States**, **Formats**, **Tags** and **Year**. Each filter
  opens and closes when you select its name; a filter you are using stays
  open, with the number of values chosen beside it.
- **Taxa** is a checklist grouped by kind of organism or topic:
  Amphibians, Birds, Fish, Invertebrates, Mammals (Bats, Marine Mammals,
  Terrestrial Mammals), Reptiles, Microclimates, Soils and Biocrust, and
  Vegetation. Check a whole group, single species, or both, and select
  **Apply**: the list shows every record with at least one of them. The
  other filters narrow the list further, and choosing two values in one of
  them shows only records with both.
- **Order by** sorts by relevance, by name or by the last change.
- Search terms match titles, descriptions, tags, species, author names and
  DOIs. Put a phrase in double quotes, such as `"greater sage-grouse"`, and
  put `-` before a word to exclude it.
- To limit the results to an area, add
  `ext_bbox=<west>,<south>,<east>,<north>` to the page address, in decimal
  degrees.

A search by area uses each dataset's generalised location, so it never
reveals exact sites. See [Location precision](tiers.md#location-precision).

## Searching through the API

The `rewi_search` action returns the same results as the **Search** page.
It takes the same `q`, `tab` and `ext_bbox` parameters:

```sh
# Datasets that match "pronghorn"
curl "https://<portal>/api/3/action/rewi_search?q=pronghorn&tab=datasets"
```

Send your [API token](getting-started.md#creating-an-api-token) to include
the records that only your account may see. Results never contain the
address of a file you cannot download. The portal's own download link
appears in its place, as described in [Downloading data](downloading.md).

## Harvested records

Some records are harvested from other catalogs over DCAT. A harvested
record says **Harvested from** and names its source. It also carries the
unvalidated-data warning, because its files stay at the source and the
portal has not checked them.
