# Wildlife field observation surveys (SolSource Established Plot 1.0.0)

**Key:** `solsource_plot_1_0_0` · **Warehouse:** none yet (validated, not warehoused)

Use this type for field surveys of wildlife at established plots, transects and
points: who surveyed which location when, what they saw, and sightings made
outside surveys. It follows the REWI SolSource Established Plot profile 1.0.0
from the REWI portal standards; the full user guide is in the standards
repository, [rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards) (`profiles/solsource-plot/docs/user-guide.md`).

## Resources

Upload one CSV per table and give each the matching resource role.

| Role | Required | One row per |
|---|---|---|
| `sites` | yes | study site |
| `site_facilities` | no | energy-facility site (one per solar or wind site) |
| `taxa` | yes | taxon named anywhere in the package, with `incidental` |
| `locations` | yes | established plot, transect or point |
| `location_groups` | no | location and grouping (block, pair, cluster) |
| `location_habitats` | no | location and ranked habitat class |
| `location_facilities` | no | location on a facility |
| `location_management` | no | management period of a location |
| `surveys` | yes | survey visit, including visits with no detections |
| `survey_covariates` | no | weather or other condition of a survey |
| `observations` | yes | detection during a survey (header only when nothing was seen) |
| `opportunistic_observations` | no | sighting made outside a survey |

The optional GeoJSON `location_geometries.geojson` (shapes of plots and
transects) goes up as a **supplementary** file for now; it is stored but not
checked.

## What is checked

- Each file against its table schema when it is uploaded: types, codes from the
  standard's vocabularies, patterns and ranges.
- The package as a whole once every file has been checked: foreign keys between
  tables (an observation's survey must exist), required tables, unique
  combinations such as one survey per location and start time, and values that
  must be greater than zero (quantities, lengths, areas). These last two are
  checked only at the package stage, so a file with a `0` quantity uploads but
  the package then fails.
- The package metadata against the profile. Problems there are shown as
  warnings, because that metadata comes from the dataset form.

The other rules of the standard (for example, `areaReductionReason` is needed
when `proportionSearched` is below 1) are not checked yet.

## Access

`site_facilities.eiaPlantCode` is sensitive and site and location coordinates
must be generalized before publication. The portal cannot yet withhold or round
individual columns, so datasets of this type cannot be made **Public**; use
Metadata only or Private.

## Example

`example/` is a fictional desert tortoise survey: one site, one variable-width
transect and one double-observer survey, with header-only files for the
optional tables it does not use.
