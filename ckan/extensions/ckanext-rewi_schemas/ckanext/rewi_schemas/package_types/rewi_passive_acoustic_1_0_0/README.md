# Acoustic detector surveys (REWI Passive Acoustic 1.0.0)

**Key:** `rewi_passive_acoustic_1_0_0` · **Warehouse:** not loaded (validated and stored only)

Use this type for data from autonomous acoustic recorders at fixed stations:
bats, birds, frogs and toads, and insects identified by sound, at solar, wind
and transmission sites and their reference sites. It records where and how
each detector was deployed and when it was recording, one row per sound file
(not the audio itself), which software or person identified what, and nightly
presence statistics. It follows the REWI Passive Acoustic profile 1.0.0 from
the REWI portal standards; the design is in the standards repository,
[rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards)
(`docs/design/rewi-passive-acoustic.md`).

## Resources

Upload one CSV per table and give each the matching resource role.

| Role | Required | One row per |
|---|---|---|
| `sites` | yes | study site |
| `site_facilities` | no | energy-facility site (one per solar or wind site) |
| `transmission_lines` | no | transmission line at a site |
| `turbines` | no | wind turbine at a site |
| `site_references` | no | pairing of a reference site with an infrastructure site |
| `taxa` | yes | taxon named anywhere in the package |
| `sampling_locations` | yes | detector station |
| `sampling_location_groups` | no | station and grouping (block, pair, cluster) |
| `sampling_location_habitats` | no | station and ranked habitat class |
| `sampling_location_facilities` | no | station on a facility (planting context, grading) |
| `sampling_location_solar_arrays` | no | station in a solar array (tracking type, panel density) |
| `sampling_location_turbines` | no | station tied to a wind turbine |
| `sampling_location_powerlines` | no | station tied to a transmission line |
| `sampling_location_management` | no | management period of a station |
| `deployments` | yes | period a detector recorded at a station, with why it ended |
| `deployment_covariates` | no | nightly weather or other condition of a deployment |
| `recordings` | yes | sound file (and channel) |
| `classification_runs` | yes | run of identification software, or a manual review |
| `identifications` | yes | label given to a recording by a run (header only when nothing was recorded) |
| `presence` | no | nightly presence statistic (for example a maximum-likelihood p-value) |

The shared tables (sites, taxa, locations and the site and location detail
tables) come from REWI core and are the same as in REWI Observational.

## What is checked

- Each file against its table schema when it is uploaded: types, codes from the
  standard's vocabularies, patterns (such as an MD5 `fileHash`) and ranges.
- The package as a whole once every file has been checked: foreign keys between
  tables (an identification's recording must exist), required tables, unique
  combinations such as one row per deployment, file name and channel, and
  values that must be greater than zero (such as `duration_s`).
- The package metadata against the profile. Problems there are shown as
  warnings, because that metadata comes from the dataset form.

The other rules of the standard (for example, a deployment ends after it
starts) are not checked yet.

## In the Warehouse

Not yet. Datasets of this type are validated and stored like any other, and
their dataset fields (states, taxa, dates, facilities) are filled from the
data, but nothing is loaded into the Evidence Warehouse. Loading acoustic data
is planned.

## Access

Site, station and turbine coordinates must be generalized before publication
and `site_facilities.eiaPlantCode` is sensitive. The portal cannot yet
withhold or round individual columns, so datasets of this type cannot be made
**Public**; use Restricted Access or Private.

## Example

`example/` is a fictional bat detector survey: two stations at one solar
site, a Kaleidoscope run as primary, a SonoBat second opinion and a manual
review of the files where they disagreed. One detector stopped when its
batteries failed. Optional tables it does not use are header-only files.
