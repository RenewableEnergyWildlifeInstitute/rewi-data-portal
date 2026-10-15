# Survey effort (REWI effort v1)

**Key:** `rewi_effort_v1` · **Warehouse:** `effort.survey_effort` (and `effort.v_all_effort`)

Use this type to record how much survey work was done, so detections can be
turned into rates: carcass searches, acoustic monitoring, telemetry and point
counts.

**Camera-trap effort is not entered here.** It is derived from the deployments
in Camtrap DP packages.

## Resources

| Role | Required | One row per |
|---|---|---|
| `effort` | yes | survey bout: `effort_id`, `facility_code` (optional), `site_id`, `site_role`, `latitude`, `longitude`, `method`, `start_ts`, `end_ts`, `effort_value`, `effort_unit`, `target_taxa`, `notes` |

Allowed `method` values: `carcass_search`, `acoustic`, `telemetry`,
`point_count`, `other`. Allowed `effort_unit` values: `searcher_hours`,
`plots_searched`, `detector_nights`, `point_counts`, `tag_days`, `hours`, `other`.

Rows without a `facility_code` are matched to a facility within 2 km of the
site, or left unlinked.

## Example

`example/effort.csv` shows two carcass searches and an acoustic deployment at a
wind facility, and a point count at a solar control site.
