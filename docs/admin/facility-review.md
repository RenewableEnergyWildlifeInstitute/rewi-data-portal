# Facility review

The Wildlife Evidence Warehouse links every camera deployment, tag
deployment, survey bout and operations event to the **facility** it
studied: a solar array, a wind farm, a reference site. That link is what
lets the Warehouse answer "everything we know about facility X" (R3).
When it cannot work out the facility, it needs your help.

## How a facility is matched

For each row, the Warehouse tries these in order and records which one
worked (`facility_match`):

1. **explicit**: the package type's facility field, for example a Camtrap
   DP deployment with `deploymentGroups` = `facility:SOL-TX-0042`, or the
   `facility_code` column of an effort or operations file;
2. **alias**: a code listed in the dataset's **Facilities** field, or a
   known alias of a facility;
3. **spatial**: the point lies within 2,000 m of a facility's footprint
   (`spatial_match_m` in the package type, or
   `rewi.warehouse.spatial_match_m`);
4. **none**: no match. The value is put on the review list.

Facilities themselves come from **Facility register** datasets
(`rewi_facility_v1`), and, if a maintainer has loaded them, from the public
USGS wind-turbine and solar databases.

## Reviewing unmatched keys

The organization dashboard's **Facility keys to review** box lists every
value from your datasets that matched nothing. Each entry shows the
dataset, the file, the value, and a suggested facility when the Warehouse
has a likely candidate.

![Facility keys to review on the organization dashboard](../assets/screenshots/facility-review.png){ .screenshot }

To fix one, choose whichever fits:

- **A typo or an old code.** Correct the facility column in the file, or
  add the right code to the dataset's **Facilities** field, and re-upload or
  save. The dataset is validated and loaded again, and the entry
  disappears.
- **The facility is not registered yet.** Publish (or ask its owner to
  publish) a `rewi_facility_v1` dataset that registers it. Your data will
  match on its next load.
- **It is not a facility** (for example a control site away from any
  facility). Leave the facility column empty. Rows without a facility are
  still loaded, with `facility_match = none`.

## Confidential facilities

A facility registered from a META-ONLY or PRIVATE dataset is
**confidential** (`rewi.warehouse.confidential_tiers`). Public maps, project
pages and the facility autocomplete show it only at its county's centroid,
and its footprint is never published. Its owner's own data still links to
it normally.
