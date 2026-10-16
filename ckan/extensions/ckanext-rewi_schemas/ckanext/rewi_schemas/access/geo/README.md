# Census cartographic boundaries (1:20m)

Used by `rewi_generalize_spatial` (architecture.md section 6.6) to replace an
owner's study area with the envelope of the counties or states it touches,
so people outside the owning organization never see exact locations.

| File | Source | Features |
|---|---|---|
| `us_counties_20m.geojson` | `cb_2023_us_county_20m.zip` (sha256 `479956f6e3cb1573705c1ceb35d17ca7cd1b5179f3947ee6adbaa274b7e931e4`) | 3222 counties and equivalents |
| `us_states_20m.geojson` | `cb_2023_us_state_20m.zip` (sha256 `0fd2d6562708ff8182c00d5d25b5556d049ecf2794d97b89ed2dac4d5e9e2c8d`) | 50 states, DC and Puerto Rico |

Downloaded from <https://www2.census.gov/geo/tiger/GENZ2023/shp/> on
2026-10-14. US Census Bureau cartographic boundary files are public domain.

Conversion: the shapefiles were read with pyshp and written as RFC 7946
GeoJSON with coordinates rounded to 4 decimal places (about 11 m, far finer
than the 1:20m generalisation itself). Only `GEOID`, `STATEFP`/`STUSPS` and
`NAME` are kept. The source datum is NAD83 (EPSG:4269); it is used as WGS84
without transformation, a difference of about a metre that is irrelevant at
county scale.

To refresh, download a newer `cb_<year>_us_{county,state}_20m.zip`, convert
the same way, update this table and run the access tests
(`test_geo.py` checks counts, validity and a few known GEOIDs).
