# Searching

This page explains how to find datasets, research projects, papers and
organizations, how to narrow the results, and how to search through the
API.

## Browse

**Browse** in the header opens `/search`, the one page that lists and
searches everything in the portal. The search box on the home page and the
search field in the header open the same page with your search. On a phone
the header's field and Browse are in the menu. The home page also has a
**Browse** row with links to each kind of record and how many there are.
Its counts are what anyone can find, Public and Restricted Access records,
so they are the same for every visitor and match the portal statistics.
Members of an organization may see more on Browse itself, because it also
lists their organization's Private datasets.

Browse searches datasets, projects and papers together and ranks them by
relevance. A badge on each result shows its kind:

| Badge | Record | Address |
|---|---|---|
| **DATASET** | Data files and their description | `/dataset/<name>` |
| **PROJECT** | A research project, which links people, datasets and papers | `/project/<name>` |
| **PAPER** | A published paper, with its DOI, authors and linked data | `/paper/<name>` |

Each result also shows its [access tier](tiers.md). A dataset also has a
validation badge: a green **VALIDATED** when its files passed the checks,
or **VALIDATING**, **VALIDATION FAILED** or **UNVALIDATED**.

You see only the records you are allowed to see. A Private dataset appears
only to members of the owning organization and to sysadmins, and the
portal does not tell anyone else that it exists.

Older links to `/dataset`, `/project`, `/paper` and `/organization` open
the matching Browse tab. If such a link used a filter that Browse does not
have, a short notice says so.

The tabs at the top of the results each show one kind of record:

- **All**, **Datasets**, **Projects** and **Papers** list records.
- **Organizations** lists the organizations that share data, by name, with
  how many of their datasets, projects and papers you can see. With a
  search or a filter, it also lists the organizations holding matching
  records. Select **See records** on an organization to browse everything
  it shares.

Each tab keeps your search and filters, so you can switch between them
freely. Data Managers and Administrators see an **Add** button for the
tab's kind of record (**Add Dataset**, **Add Project**, **Add Paper**).

![Search results, with the type tabs (1), the filters (2), and the type and tier badges (3)](../assets/screenshots/search.png){ .screenshot }

## Narrowing the results

You can narrow and order the results in these ways:

- The tabs limit the list to one kind of record.
- The filters on the left limit the list by **Organizations**,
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
- **Order by** sorts by relevance, by name, by the last change or with
  the newest first. On the **Organizations** tab it sorts by name.
- Above the results, each filter in use has a **×** to remove it, and
  **Clear all** removes them all but keeps your search.
- Search terms match titles, descriptions, tags, species, author names and
  DOIs. Put a phrase in double quotes, such as `"greater sage-grouse"`, and
  put `-` before a word to exclude it.
- To limit the results to an area, add
  `ext_bbox=<west>,<south>,<east>,<north>` to the page address, in decimal
  degrees.

A search by area uses each dataset's generalised location, so it never
reveals exact sites. See [Location precision](tiers.md#location-precision).

## Searching through the API

The `rewi_search` action returns the same records as **Browse** (the
**Organizations** tab is not part of it; use `organization_list`).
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
