# Camera trap surveys (REWI Camera Trap 1.0.0)

**Key:** `rewi_camera_trap_1_0_0` · **Warehouse:** not loaded yet (validated and stored only)

Use this type for data from camera traps at fixed sampling locations at solar,
wind and transmission sites and their reference sites. It records each camera
station, how and when each camera was deployed and why it stopped, one row per
image or video (not the files themselves), which software or person
identified what, and the counts per image or per event. It follows the REWI
Camera Trap profile 1.0.0 from the REWI portal standards: Camtrap DP 1.0.2
with REWI names and the REWI core tables. The design and the field-by-field
crosswalk to Camtrap DP are in the standards repository,
[rewi_portal-standards](https://github.com/RenewableEnergyWildlifeInstitute/rewi_portal-standards)
(`docs/design/rewi-camera-trap.md`, `docs/crosswalks/camtrap-dp.md`).

**Prefer this type to plain Camtrap DP (`camtrap_dp_1_0_2`) for new camera
data.** Its sites, sampling locations, facility details and taxa are the same
tables as in REWI Observational and REWI Passive Acoustic, so questions about
biodiversity at energy sites can draw on cameras, acoustic detectors and
surveys together. Plain Camtrap DP stays for data that already exists only in
that format.

## Resources

Upload one CSV per table and give each the matching resource role.

| Role | Required | One row per |
|---|---|---|
| `sites` | yes | study site |
| `site_facilities` | no | energy-facility site (one per solar or wind site) |
| `transmission_lines` | no | transmission line at a site |
| `turbines` | no | wind turbine at a site |
| `curtailment_regimes` | no | turbine curtailment regime |
| `turbine_curtailment_regimes` | no | turbine and the regime it ran |
| `site_references` | no | pairing of a reference site with an infrastructure site |
| `taxa` | yes | taxon named anywhere in the package |
| `sampling_locations` | yes | camera station |
| `sampling_location_groups` | no | station and grouping (block, pair, cluster) |
| `sampling_location_habitats` | no | station and ranked habitat class |
| `sampling_location_facilities` | no | station on a facility (planting context, grading, fencing) |
| `sampling_location_solar_arrays` | no | station in a solar array |
| `sampling_location_turbines` | no | station tied to a wind turbine |
| `sampling_location_powerlines` | no | station tied to a transmission line |
| `sampling_location_management` | no | management period of a station |
| `deployments` | yes | period a camera worked at a station, with why it ended |
| `media` | yes | image or video |
| `classification_runs` | yes | run of identification software (e.g. MegaDetector, SpeciesNet), or a manual review |
| `identifications` | yes | label given to an image or an event by a run (header only when nothing was labelled) |

The shared tables, including `classification_runs`, come from REWI core and
are the same as in the other REWI types.

## What is checked

- Each file against its table schema when it is uploaded: types, codes from the
  standard's vocabularies, patterns (such as `fileMediatype`) and ranges (such
  as `cameraTilt_deg` from -90 to 90).
- The package as a whole once every file has been checked: foreign keys between
  tables (an identification's image must exist), required tables, unique
  codes, and values that must be greater than zero (such as `bboxWidth`).
- The package metadata against the profile. Problems there are shown as
  warnings, because that metadata comes from the dataset form.

The other rules of the standard (for example, an image falls within its
deployment, or a review names the row it judged) are not checked yet.

## In the Warehouse

Not yet. Datasets of this type are validated and stored like any other, and
their dataset fields (states, taxa, dates, facilities) are filled from the
data. Loading is planned by extending the `camtrap` Warehouse schema with
sampling location, site and facility links.

## Access

Site and station coordinates must be generalized before publication and
`site_facilities.eiaPlantCode` is sensitive. The portal cannot yet withhold or
round individual columns, so datasets of this type cannot be made **Public**;
use Restricted Access or Private. Images showing people are marked
`filePublic` false.

## Example

`example/` is a fictional study: one camera at a fence gap of a solar site and
one on a paired restored-habitat reference site. SpeciesNet labelled every
image; an analyst reviewed them all (a dog relabelled as a coyote, a blank
that was a coyote, an empty frame rejected) and then counted animals per
event. The reference camera stopped when its batteries failed. Optional tables
it does not use are header-only files.
