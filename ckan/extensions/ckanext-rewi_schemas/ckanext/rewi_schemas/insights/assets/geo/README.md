# US states, Census cartographic boundaries (1:20m)

`us_states_20m.geojson` gives the state shapes of the coverage map
(`/insights/coverage`) and the logged-in state map (`/insights/explore`).
The actions `rewi_stats_coverage` (level `state`) and `rewi_stats_registered`
attach these geometries to the mart rows (`insights/geo.py`), so the
Warehouse never has to ship polygons to the web.

| File | Source | Features | sha256 of this file |
|---|---|---|---|
| `us_states_20m.geojson` | `cb_2023_us_state_20m.zip` (sha256 `0fd2d6562708ff8182c00d5d25b5556d049ecf2794d97b89ed2dac4d5e9e2c8d`) | 50 states, DC and Puerto Rico (52) | `1fd894cc163656726fbef9f1e73a3da1d5ed71871d8e57d286af4cfe5dfe6c32` |

The file is a copy of `access/geo/us_states_20m.geojson` (component access
converted it; see `access/geo/README.md` for the download date and the
conversion: RFC 7946 GeoJSON, coordinates rounded to 4 decimals, properties
`GEOID`, `STUSPS`, `NAME`). US Census Bureau cartographic boundary files are
public domain.

The map draws at 1:20m, while the Warehouse assigns states with the 1:500k
files (`core.us_state`). Both are Census cartographic boundaries keyed by the
same state FIPS code, so a state's numbers and its shape always match.

To refresh, copy the newer converted file from `access/geo/`, update the
table above and run `tests/insights/test_units.py` (it checks the count, the
keys and that every feature has a polygon).
