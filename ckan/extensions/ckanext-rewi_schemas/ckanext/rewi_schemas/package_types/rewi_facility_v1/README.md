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
| `facilities` | yes | facility: `facility_code`, `name`, `technology`, `capacity_mw`, `status`, `commercial_operation_date`, `latitude`, `longitude`, `footprint_wkt` (optional `aliases`, separated by `\|`) |
| `characteristics` | no | dated version of a facility's characteristics, `valid_from` to `valid_to` (blank = current). Solar: `panel_mount`, `panel_height_min_m`, `row_spacing_m`, `ground_cover_ratio`, `fence_type`, `fence_height_m`, `wildlife_permeable_fence`, `vegetation_cover`, `total_area_ha`, `lighting`. Wind: `turbine_count`, `hub_height_m`, `rotor_diameter_m` |
| `infrastructure` | no | turbine, array block or other unit, with a location or WKT geometry |

`facility_code` in `characteristics` and `infrastructure` must appear in
`facilities` in the same package.

Codes look like `SOL-TX-0042`: technology prefix, state, number. Upper-case
letters, digits and hyphens only.

## Confidential locations

Facilities loaded from META-ONLY or PRIVATE datasets are marked
location-confidential: public maps show the county centroid only.

## Example

`example/` holds a Texas solar facility with two characteristic versions (the
fence was replaced with a wildlife-friendly design in 2023) and a Wyoming wind
facility.
