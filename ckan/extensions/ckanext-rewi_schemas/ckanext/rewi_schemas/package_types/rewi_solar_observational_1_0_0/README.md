# Wildlife field observation surveys (REWI Solar Observational 1.0.0)

**Key:** `rewi_solar_observational_1_0_0` · **Warehouse:** `solar_obs.*` (and `effort.v_plot_effort`)

Use this type for field surveys of wildlife at established plots, transects and
points: who surveyed which location when, what they saw, and sightings made
outside surveys. It follows the REWI Solar Observational profile 1.0.0
from the REWI portal standards; the full user guide is in the standards
repository, [rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards) (`profiles/rewi-solar-observational/docs/user-guide.md`).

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

## In the Warehouse

Once the package is valid, it is loaded into the Evidence Warehouse's `plot`
schema: sites, locations, the taxon list, surveys, survey covariates, and
observations (survey observations and opportunistic sightings together).
`location_groups`, `location_habitats` and `location_management` are checked
and kept with the files, but not loaded yet.

**Search effort.** Every survey's effort is worked out as the standard's user
guide describes it, time x people x coverage, and stored with the survey:

| Value | From | If blank |
|---|---|---|
| Search minutes | `searchDuration_min` | `eventEnd` minus `eventStart` |
| Observers | `observerCount` | 1 plus the `secondaryObserverIDs` codes (separated by `;`) |
| Person-minutes | minutes x observers | |
| Area searched | `searchedArea_m2` | `proportionSearched` x the location's `designArea_m2` (else `length_m` x `width_m`, else the circle of `radius_m`) |
| Length searched | `proportionSearched` x `length_m` | |

Aborted surveys are kept but carry no effort. Survey effort is part of this
package: there is no separate effort package type.

**Facilities.** Each location is linked to an energy facility. When its site
has an `eiaPlantCode` in `site_facilities`, the location gets the facility
registered with that EIA plant code. Otherwise it gets the facility named in
the dataset's Facilities field, or the facility within 2 km of the location.
Locations that match nothing appear in your organization's review queue. A
plot survey never creates a facility.

## Access

`site_facilities.eiaPlantCode` is sensitive and site and location coordinates
must be generalized before publication. The portal cannot yet withhold or round
individual columns, so datasets of this type cannot be made **Public**; use
Restricted Access or Private. In the Warehouse, the exact coordinates and EIA plant
codes are readable only by the loader and by analysts: the portal's pages and
apps see counts and survey effort only, and only from datasets whose owners
allow aggregate use.

## Example

`example/` is a fictional desert tortoise survey: one site, one variable-width
transect and one double-observer survey, with header-only files for the
optional tables it does not use.
