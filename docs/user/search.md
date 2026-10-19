# Searching

## One search for datasets, projects and papers (R16)

The search box on the home page, and the magnifier in the header, open
`/search`. It runs a single relevance-ranked search across three kinds of
record:

| Badge | Record | What it is |
|---|---|---|
| **DATASET** | `/dataset/<name>` | Data files plus their description |
| **PROJECT** | `/project/<name>` | A research project that links people, datasets and papers |
| **PAPER** | `/paper/<name>` | A published paper, with its DOI, authors and linked data |

Each result card also shows the dataset's **access tier** badge and, for
datasets, its **validation** badge.

![Unified search results with the type tabs, the facets and the tier and validation badges outlined](../assets/screenshots/search.png){ .screenshot }

## Narrowing results

- **Tabs** at the top limit the list to one record type.
- **Facets** on the left filter by organization, access tier, package type,
  validation status, research project, species (`rewi_taxa`), state, file
  format, tag and year.
- **Search terms** match titles, descriptions, tags, species, author names
  and DOIs. Use quotes for a phrase (`"greater sage-grouse"`) and `-` to
  exclude a word.
- **Map search.** On `/dataset`, the spatial filter limits results to a
  drawn bounding box. Every dataset's location is generalised to the
  county or state envelope its owner chose, so a map search never reveals
  exact sites. See [Access tiers](tiers.md#location-precision).

You only see records you may see. PRIVATE datasets appear only to members
of the owning organization and sysadmins. Nobody else is told they exist.

## The per-type lists

`/dataset`, `/project` and `/paper` are the standard CKAN lists, each
limited to one record type. `/package-types` lists the data-package types
the portal validates (see [Uploading data](uploading.md)).

## Searching through the API

The same search is available to scripts:

```sh
# All three record types, with facets
curl "https://<portal>/api/3/action/package_search?q=pronghorn&fq=dataset_type:(dataset OR project OR paper)&facet.field=[\"dataset_type\",\"rewi_access_tier\"]"
```

The `rewi_search` action returns the same results as the web search,
including the type facets. Search results never contain the file URLs of
data you cannot download. Those are replaced with the gated download link
described in [Downloading data](downloading.md).

## Harvested records

Some records were harvested from other catalogs using DCAT (R14). They
carry a "Harvested from *source*" notice and the unvalidated-data warning,
because their files live at the source and were never checked here.
