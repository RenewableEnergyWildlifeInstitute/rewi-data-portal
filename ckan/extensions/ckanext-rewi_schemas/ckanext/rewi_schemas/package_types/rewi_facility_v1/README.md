# Facility register (REWI facility v1)

**Key:** `rewi_facility_v1` · **Warehouse:** `core.facility`, `core.facility_alias`,
`facility.characteristics`, `facility.infrastructure_unit`

Use this type to register renewable-energy facilities (and unbuilt reference
sites) and to describe how they are built and managed. The `facility_code` you
assign here is how camera-trap, movement, effort and operations packages link to
a facility.

## Resources

| Role | Required | One row per |
|---|---|---|
| `facilities` | yes | facility: `facility_code`, `name`, `technology`, `capacity_mw`, `status`, `commercial_operation_date`, `latitude`, `longitude`, `footprint_wkt` (optional `eia_plant_code`; optional `aliases`, separated by `\|`) |
| `characteristics` | no | dated version of a facility's characteristics, `valid_from` to `valid_to` (blank = current). Solar: `panel_mount`, `panel_height_min_m`, `row_spacing_m`, `ground_cover_ratio`, `fence_type`, `fence_height_m`, `wildlife_permeable_fence`, `vegetation_cover`, `total_area_ha`, `lighting`. Wind: `turbine_count`, `hub_height_m`, `rotor_diameter_m` |
| `infrastructure` | no | turbine, array block or other unit, with a location or WKT geometry |

`facility_code` in `characteristics` and `infrastructure` must appear in
`facilities` in the same package.

Codes look like `SOL-TX-0042`: technology prefix, state, number. Upper-case
letters, digits and hyphens only.

## EIA plant codes

`eia_plant_code` is the facility's U.S. EIA plant code (the EIA-860 plant
ID), an integer from 1 to 999999, the same values as `eiaPlantCode` in the
REWI standards. It is optional and unique within the package.

The Warehouse records it as the alias `EIA-<code>` (for example
`EIA-65511`), the form USWTDB/USPVDB seeding uses. Other packages can then
name the facility by its EIA plant code: write `EIA-65511` wherever a
facility code is accepted, e.g. `facility:EIA-65511` in a Camtrap
`deploymentGroups` value or `EIA-65511` in the dataset's facility list. A
bare number such as `65511` is not read as an EIA plant code.

An EIA plant code can belong to one facility only. If `EIA-<code>` already
belongs to a different facility, for instance one seeded from USPVDB as
`SOL-TX-E65511` or one registered by another package, the load fails with an
error naming both facility codes, and the previous load stays current. To
register a seeded plant, use its seeded `facility_code`: the package then
takes that facility over, keeping its links. Otherwise correct or remove
`eia_plant_code`.

## Confidential locations

Facilities loaded from Restricted Access or Private datasets are marked
location-confidential: public maps show the county centroid only.

## Example

`example/` holds a Texas solar facility with two characteristic versions (the
fence was replaced with a wildlife-friendly design in 2023) and a Wyoming wind
facility. The Texas facility's EIA plant code, 999042, is made up.
