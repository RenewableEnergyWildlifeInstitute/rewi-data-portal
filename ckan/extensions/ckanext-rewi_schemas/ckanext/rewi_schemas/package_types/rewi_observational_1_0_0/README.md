# Wildlife field observation surveys (REWI Observational 1.0.0)

**Key:** `rewi_observational_1_0_0` · **Warehouse:** `renewable_wildlife_obs.*`, the shared `core.rewi_site`, `core.sampling_location*` and `core.package_taxon` (and `effort.v_plot_effort`)

Use this type for field surveys of wildlife at established plots, transects
and points, at solar, wind and transmission sites and their reference sites:
who surveyed which location when, what they saw, and sightings made outside
surveys. It follows the REWI Observational profile 1.0.0 (called REWI Solar
Observational until December 2026) from the REWI portal standards; the full
user guide is in the standards repository,
[rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards)
(`profiles/rewi-observational/docs/user-guide.md`).

## Resources

Upload one CSV per table and give each the matching resource role.

| Role | Required | One row per |
|---|---|---|
| `sites` | yes | study site |
| `site_facilities` | no | energy-facility site (one per solar or wind site) |
| `transmission_lines` | no | transmission line at a site |
| `turbines` | no | wind turbine at a site |
| `site_references` | no | pairing of a reference site with an infrastructure site |
| `taxa` | yes | taxon named anywhere in the package, with `incidental` |
| `sampling_locations` | yes | established plot, transect or point |
| `sampling_location_dimensions` | no | location with a size or shape (length, width, radius, truncation distance, design area) |
| `sampling_location_groups` | no | location and grouping (block, pair, cluster) |
| `sampling_location_habitats` | no | location and ranked habitat class |
| `sampling_location_facilities` | no | location on a facility (planting context, grading) |
| `sampling_location_solar_arrays` | no | location in a solar array (tracking type, panel density) |
| `sampling_location_turbines` | no | location tied to a wind turbine |
| `sampling_location_powerlines` | no | location tied to a transmission line |
| `sampling_location_management` | no | management period of a location |
| `surveys` | yes | survey visit, including visits with no detections |
| `survey_covariates` | no | weather or other condition of a survey |
| `observations` | yes | detection during a survey (header only when nothing was seen) |
| `opportunistic_observations` | no | sighting made outside a survey |

The shared tables (sites, taxa, locations and the site and location detail
tables) come from REWI core and are the same in every REWI profile;
`sampling_location_dimensions`, the survey tables and the observation tables belong
to this profile.

The optional GeoJSON `sampling_location_geometries.geojson` (shapes of plots and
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

Once the package is valid, it is loaded into the Evidence Warehouse. Sites,
sampling locations (with their dimensions, facility and solar-array details),
habitats, management periods, groups and the taxon list go to the `core`
tables every REWI type shares (`core.rewi_site`, `core.sampling_location*`,
`core.package_taxon`); surveys, survey covariates, and observations (survey
observations and opportunistic sightings together) go to the
`renewable_wildlife_obs` schema. `site_references`, `turbines`,
`transmission_lines`, `sampling_location_turbines` and `sampling_location_powerlines`
are checked and kept with the files, but not loaded: the Warehouse has no
tables for them yet, and the load says so in a warning.

**Search effort.** Every survey's effort is worked out as the standard's user
guide describes it, time x people x coverage, and stored with the survey:

| Value | From | If blank |
|---|---|---|
| Search minutes | `searchDuration_min` | `eventEnd` minus `eventStart` |
| Observers | `observerCount` | 1 plus the `secondaryObserverIDs` codes (separated by `;`) |
| Person-minutes | minutes x observers | |
| Area searched | `searchedArea_m2` | `proportionSearched` x the location's `designArea_m2` (else `length_m` x `width_m`, else the circle of `radius_m`), from `sampling_location_dimensions` |
| Length searched | `proportionSearched` x `length_m` (`sampling_location_dimensions`) | |

Aborted surveys are kept but carry no effort. Survey effort is part of this
package: there is no separate effort package type.

**Facilities.** Each location is linked to an energy facility. When its site
has an `eiaPlantCode` in `site_facilities`, the location gets the facility
registered with that EIA plant code. Otherwise it gets the facility named in
the dataset's Facilities field, or the facility within 2 km of the location.
Locations that match nothing appear in your organization's review queue. A
plot survey never creates a facility.

## Access

`site_facilities.eiaPlantCode` is sensitive and site, location and turbine
coordinates must be generalized before publication. The portal cannot yet withhold or round
individual columns, so datasets of this type cannot be made **Public**; use
Restricted Access or Private. In the Warehouse, the exact coordinates and EIA plant
codes are readable only by the loader and by analysts: the portal's pages and
apps see counts and survey effort only, and only from datasets whose owners
allow aggregate use.

## Example

`example/` is a fictional desert tortoise survey: one site, one variable-width
transect (its length in `sampling_location_dimensions`) and one double-observer
survey, with header-only files for the optional tables it does not use.
