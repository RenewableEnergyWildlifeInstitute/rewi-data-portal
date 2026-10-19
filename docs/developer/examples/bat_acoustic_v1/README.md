# Bat acoustic monitoring (REWI bat acoustic v1)

Acoustic monitoring of bats at renewable-energy facilities: where each
detector recorded, and how many bat passes it recorded per night and
species (or species group).

## Resources

| Role | File | Contents |
|---|---|---|
| `detectors` | `detectors.csv` | One row per detector deployment: position, mount, height, the nights recorded and the facility. |
| `passes` | `passes.csv` | One row per detector, night and species group, with the number of passes. Every `detector_id` must exist in `detectors`. |

Detector nights are the survey effort: report the nights a detector really
recorded, excluding failures.

## Example

`example/` holds a three-detector package at the demo wind facility
`WND-WY-0007`, including one control detector away from the facility.
