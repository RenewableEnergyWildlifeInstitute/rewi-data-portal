# Animal movement tracks (REWI movement v1)

**Key:** `rewi_movement_v1` · **Column names:** [Movebank Attribute Dictionary](http://vocab.nerc.ac.uk/collection/MVB/current/) ·
**Warehouse:** `movement.animal`, `movement.tag`, `movement.tag_deployment`, `movement.gps_fix`

Use this type for GPS telemetry: collars, backpack tags, ear tags. A Movebank
study export needs little or no renaming.

## Resources

| Role | Required | One row per | Key columns |
|---|---|---|---|
| `reference-data` | yes | tag deployment | `tag-id`, `animal-id`, `animal-taxon`, `deploy-on-date`, `deploy-off-date` |
| `gps` | yes | GPS fix | `event-id`, `timestamp`, `location-lat`, `location-long`, `gps:hdop`, `gps:satellite-count`, `tag-local-identifier`, `individual-local-identifier` |

All timestamps are **UTC**, for example `2023-02-14 18:00:00`.

Every fix must belong to a deployment: the pair
(`tag-local-identifier`, `individual-local-identifier`) in `gps` must appear as
(`tag-id`, `animal-id`) in `reference-data`. The package check reports any fix
that does not.

## Linking deployments to facilities

Put `facility:<FACILITY CODE>` in `study-site` (for example
`facility:WND-WY-0007`). Otherwise the deployment is matched by
`deploy-on-latitude`/`deploy-on-longitude` to a facility within 2 km.

## Example

`example/` holds two pronghorn collar deployments and five fixes.
