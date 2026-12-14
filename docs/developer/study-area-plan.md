# Study area maps: build plan

Status: **built, not yet released** (2026-11-20). Tasks 1 to 5 below are done. Sensitive-taxa blocking and the preview screenshots followed on 2026-12-08; see "Left for later". This is the working plan for
the client request to let contributors add a study area to a dataset, show
it on the dataset page, and overlay all of a project's datasets on one
map, while keeping the access-tier location rules.

It was produced by three independent plans, an evaluator that checked
their claims against the code, and separate security and user-experience
reviews. The sections are kept in the order they were written: the
**client decisions** at the top override everything below them, and the
**final revisions** at the end override the original combined plan where
they conflict.

## Client decisions (2026-11-20)

These override the recommendations in "Decisions for the client" further
down.

1. The study area is **prompted on upload, not required**.
2. A dataset with sites in several states is shown as **one box per state**,
   not one box around everything.
3. **Approved access-request holders see the exact shape**, like members.
   If they can get the data they already have the locations, and it makes
   their own view of the dataset page and of projects they build with it
   easier. The project overlay is therefore computed per viewer: each
   person sees exact shapes for the datasets they can access and
   generalised shapes for the rest.
4. **Census outlines** are the default basemap; OpenStreetMap tiles are an
   option.
5. **Freehand drawing** is allowed (polygons, lines and points), not only
   boxes.
6. Contributors may upload and view an **exact shape**; the preview warns
   for now. Display is blocked for anyone without the right permissions.
   Enforcement for sensitive taxa can come later. **Built 2026-12-08**
   (see "Sensitive taxa" below).
7. **GeoJSON, KML and KMZ** files are accepted (KML/KMZ parsed on the
   server). The docs explain how to get from a shapefile to one of these,
   and the form has an info icon whose tooltip links to that section.

## Build tasks

1. Harden geometry parsing and generalisation (`access/geo.py`): robust
   `clean()`, KML/KMZ, one box per state, small areas from one unit,
   nearest county for coastal sites, minimum area via equal-area county
   clusters, preview warnings.
2. Validators, `rewi_spatial_source`, `PackageAccess.sees_exact` (member,
   sysadmin, active grantee), warehouse precedence, project schema, the
   `reclean-spatial` CLI.
3. Upload widget: the "Where were the data collected?" fieldset with
   upload/draw/paste, preview action, info icon, "use data area" and
   "remove" options.
4. Dataset map and project overlay map.
5. Tests, docs, live verification, commit.

Decisions taken while building, within the plan:

- **Projects never use `exact`** (security review S4, option 1): checking
  "every dataset in the project is Public and exact" on every save would
  be fragile, and a project area is rarely worth the risk.
- **No pyproj**: areas use a Lambert cylindrical equal-area projection on
  the authalic sphere and distances use haversine, so `geo.py` needs only
  shapely and numpy (pyproj is not in `requirements-ext.txt`).
- **Own drawing tool** instead of Leaflet.draw: points, lines and areas by
  clicking, on rewi_insights' vendored Leaflet 1.9.4, so no second Leaflet
  build is loaded.
- **OpenStreetMap tiles are on by default** (client decision, 2026-11-20;
  `rewi.study_area.tiles_url`, docs/maintainer/config-reference.md; empty
  turns them off). Every map offers Street map / Outlines only; tiles stop
  at zoom 9 and send an origin-only Referer.
- **Exact shapes next to restricted datasets need a confirmation**
  (client decision 2026-11-20, option 2 of four; S5): a Public dataset in
  a research project that also has non-public datasets (Private included)
  can use `exact` only with "I understand" (`rewi_spatial_confirmed`). It
  is stored, so later saves do not ask again, and cleared when the
  precision changes. Pipeline and harvest writes are not asked.
- **Comments renumbered E18**; study areas are E17 (the duplicate E14 is
  fixed: E14 stays the Warehouse).

Left for later, now done (client decisions 2026-12-08):

- **Blocking `exact` for sensitive taxa: built.** The list is REWI's
  `core/vocabularies/sensitive-taxa.csv` in the portal standards
  (`scientificName,taxonRank,reason,status,addedInVersion`; a `genus` row
  covers every species in it, `deprecated` rows are ignored). The vendor
  script copies it to
  `package_types/rewi_solar_observational_1_0_0/vocabularies/`, and
  `access/sensitive_taxa.py` reads it from there for every dataset,
  whatever its type; `rewi.sensitive_taxa.path` points elsewhere. When a
  dataset's `rewi_taxa` (typed or derived) match the list, `exact` is not
  allowed: `rewi_generalize_spatial` refuses a person's save, naming the
  taxon, and coarsens pipeline (`rewi_internal`) and harvest writes to
  `county` with an owner-only `rewi_derived_notes` note (field
  `rewi_location_precision`, kind `sensitive_taxon`). `rewi_taxa` is
  validated after the precision field (S7), so the rule converts the raw
  value itself. A list that cannot be read makes `exact` unavailable for
  any dataset that names taxa, rather than blocking nothing. The preview
  takes the form's `taxa`, returns `sensitive_taxa`, and turns the Exact
  shape option off. **The list itself is pending:** it has headers only
  until REWI scientists fill it in, and until then nothing is blocked.
- **Before/after screenshots of the preview: done** (`study-area-org.png`
  and `study-area-public.png` in `docs/user/uploading.md`).

---

## Original combined plan

Client request: "allow users to display a geojson which shows the coverage of a dataset. This should be prompted on upload. Additionally, this geospatial file should be viewable in a small inset map on the dataset page. Project pages should show the overlays of all dataset geospatial uploads in one inset map ... while respecting the privacy requirements associated with the license types [access tiers]."

Built from three independent plans and one evaluator who verified their claims against the code. Paths are relative to ckan/extensions/ckanext-rewi_schemas/ckanext/rewi_schemas/ unless stated.

### 0. What exists and what is broken today (verified)
- The coverage area already exists: dataset `spatial` (published) + `rewi_spatial_exact` (owner's geometry, members only) + `rewi_location_precision` (exact|county|state; exact only for Public). Validator `rewi_generalize_spatial` (access/validators.py) publishes the county/state envelope (access/geo.py with Census 20m states/counties). `rewi_spatial_exact` is stripped for non-members (access/redaction.py), dropped from Solr (`UNINDEXED_KEYS`, redaction.py:79), never in DCAT, stubbed in activity for outsiders (access/activity.py). Solr `ext_bbox` is built from `spatial` only (ckanext-spatial plugin.py:165-184).
- Broken 1: `rewi_spatial_exact` stores the RAW input text (`_as_text(source)`, validators.py:149-153,180,186): Feature `properties` (site names, notes), `crs`, foreign members, Z values survive. Old activity snapshots for members also hold it.
- Broken 2: no basemap configured (no `ckanext.spatial.common_map.*`); ckanext-spatial's common_map.js shows "No map provider set" — the existing project facility map draws points on a blank map.
- Broken 3: warehouse/jobs.py:228-231 `write_back` overwrites `spatial` with the data extent on every load — it would silently replace an owner's area.
- Broken 4: the project's own `spatial` (rewi_project.json:155-162) is free text, never generalised, only a help-text warning.
- Validation order: navl validates keys by length then alphabetically, NOT schema order. Field order on the form is free; a new field validated after `rewi_location_precision` must not be read by its validator unvalidated.

### 1. Data and validation
1. `access/geo.py` new `clean(value)` (server side; the browser is never trusted):
   - Input: bare geometry, Feature or FeatureCollection; types Polygon, MultiPolygon, Point, MultiPoint, LineString, MultiLineString; GeometryCollection flattened.
   - Reject a `crs` member that is not CRS84 / EPSG:4326 ("reproject to WGS84"); reject out-of-range coordinates; warn (preview only) when the centre is outside North America (swapped lat/lon).
   - Drop Z/M; `make_valid`; round to 6 decimals; rebuild from shapely `mapping()` so every `properties`, `crs`, `bbox` and foreign member is gone.
   - Limits in `access/config.py`: reject input over 1 MB or 1,000 features; simplify (preserve topology) down to 5,000 vertices; the preview reports when it simplified.
   - `generalize()` gains a minimum generalised area: an envelope under ~2,500 km² is snapped outward (existing `_snap(bounds, 0.5)`), so a tiny county or independent city is not effectively a site.
2. `access/validators.py`: `rewi_spatial_exact` stores `json.dumps(clean(source))`, never raw text; `spatial` is generalised from the cleaned geometry.
3. New hidden field `rewi_spatial_source` (`upload|drawn|data|harvest`) with a validator that keeps the stored value when the field is absent (form edits would otherwise drop a form-less extra). Backfill: datasets with `rewi_warehouse_load_id` -> `data`, others with spatial -> `upload`.
4. `warehouse/jobs.py` `write_back`: patch `spatial` only when the stored source is `data` or absent — an owner's area always wins.
5. Project schema: add `rewi_location_precision` (default county; exact only for Public projects) and `rewi_spatial_exact` to `rewi_project.json` and reuse the same validator, so a project's own study area is generalised like a dataset's.
6. CLI `ckan rewi-access reclean-spatial`: re-clean every dataset's and project's stored geometry, then rebuild the search index. (Old member-only activity snapshots keep their raw text; accepted, documented.)

### 2. Capture on upload ("prompted")
- Prompted, not required: a required choice would break API, DCAT harvest, seed and import creation and edits of existing datasets.
- `spatial` on the dataset form gets a new snippet `templates/scheming/form_snippets/rewi_coverage.html`, placed directly under "Location precision" on stage 1 of /dataset/new:
  - Upload a .geojson/.json file (read in the browser with FileReader into the textarea; never stored as a CKAN resource, which would follow download rules and bypass generalisation).
  - Draw a rectangle (Leaflet.draw 0.4.14 from ckanext-spatial's `spatial_query_js` bundle, loaded instead of `dataset_map_js`, never both; `showArea:false`).
  - Paste GeoJSON (the textarea stays for no-JS and API users).
  - A two-layer preview: "Your area (your organization only)" and "What everyone else sees", from a new side-effect-free action `rewi_spatial_preview(geometry, precision, tier)` (access/actions.py + auth.py; caller must be able to create datasets in some organization). It returns the cleaned geometry, the generalised shape, the county/state names, and warnings (simplified, outside North America, "a county-level area still tells people which county").
  - On edit the widget is populated from `rewi_spatial_exact` when the viewer has it (members), so owners see their own shape, not the envelope.
  - For package types with a spatial extent: "Leave blank and we'll fill this from your validated data; add a file to override."
- Prompts: a callout in `theme/templates/package/new.html`; a nudge on `templates/rewi/package_import.html` and on the dataset page for users who can edit it when `spatial` is empty ("Add a coverage area").
- Same snippet on the project form for the project's study area.

### 3. Privacy model (unchanged rules, new channels)
| Viewer | Dataset page inset | Project overlay | API / search / Solr | DCAT | Activity |
|---|---|---|---|---|---|
| Anonymous | `spatial`: county/state envelope, or exact only for Public+exact; Private is 404 | generalised `spatial` of the project's Public and Restricted Access datasets | `spatial` only; bbox of `spatial` | `spatial` only; Private never | stub |
| Signed-in non-member | same | same | same | same | stub |
| Grantee (Restricted Access) | same (a grant covers data files, not exact metadata) | same | same | same | stub |
| Org member | envelope + dashed exact layer "Only your organization sees this" | same as everyone (one cacheable overlay; Private datasets only counted, even for members) | + `rewi_spatial_exact` (existing) | same | full (existing) |
| Sysadmin | as member | as member | everything | same | full |

Leak controls (new enforcement point **E17 "Coverage maps"**; also fix the duplicate E14 in docs/architecture.md 6.4):
- Dataset templates read geometry only from the already-redacted `pkg` dict (`package_show`), never from `model.Package.extras` or with `ignore_auth`. The exact layer is rendered only when `pkg.rewi_spatial_exact` is present after redaction.
- The project overlay helper reads only the `spatial` extra of `rollup.project_datasets()` (ORM objects whose extras still contain `rewi_spatial_exact` — the helper must never touch that key; a test pins it).
- GeoJSON feature properties are whitelisted to name, title, tier; popups are built with `.text()`, never HTML.
- Geometry goes into auto-escaped `data-module-*` attributes; no separate `coverage.geojson` endpoint (one fewer channel).
- Basemap tiles (when enabled) are requested with `referrerPolicy:'no-referrer'` and `maxZoom: 9`, so a third-party tile server cannot see a member zoomed into an exact site. Caddy already sends `Referrer-Policy: strict-origin-when-cross-origin`.

### 4. Maps
- Generalise `research/assets/js/rewi-facility-map.js` into `rewi-map.js` (keep the `rewi-facility-map` module name as an alias). Options: layers (each a GeoJSON with a style), exact layer, map config, max zoom.
- Basemap: default **Census outlines** (US states, plus simplified counties loaded lazily at zoom ≥ 6), drawn with L.geoJSON — $0, no third-party requests, matches the insights maps. Hide ckanext-spatial's "No map provider set" control. OpenStreetMap tiles can be switched on with `ckanext.spatial.common_map.type = custom` (+ URL and attribution), with the tile guards above. This also fixes the blank project facility map.
- Dataset inset: a "Coverage" block in the sidebar "At a glance" (`theme/templates/package/snippets/info.html`), caption "Shown at county level" / "Shown at state level" / "Exact". Hidden when there is no `spatial`.
- Project overlay: helper `rewi_project_coverage(pkg)` in `research/helpers.py` on `rollup.project_datasets()`: one feature per dataset (generalised `spatial`; exact Public shapes simplified at 0.01°), the project's own generalised area dashed, coloured by tier, at most 300 features with "N more not drawn", and "N restricted datasets not shown" from the existing project summary. ONE map in `research/templates/project/read.html` with a layers control (study area, dataset coverage, facilities), replacing the facility-only map.

### 5. Tests
- `tests/access/test_geo.py`: types, crs rejection, out-of-range, properties/bbox/foreign members stripped, Z dropped, rounding, 1 MB / 1,000-feature limits, simplification to 5,000 vertices, GeometryCollection flattening, minimum-area snap.
- Leak tests extending `tests/access/test_channels.py` / `test_matrix.py` (they already plant coordinates): a sentinel vertex AND a sentinel property in a Restricted Access county dataset and in a project area; viewers anonymous, non-member, grantee, expired grantee, member, sysadmin; channels dataset and project HTML, `package_show`, `package_search` (with and without `fl`), `resource_search`, followee lists, activity, DCAT `.rdf`/`.jsonld`, `datapackage.json` export, warehouse catalog, a Solr `ext_bbox` query around the site.
- The sentinel property is never stored; `write_back` keeps an uploaded area; a Private dataset in a project is counted, not drawn; the overlay helper never reads `rewi_spatial_exact`; `rewi_spatial_source` survives a form edit; the edit widget shows members their exact shape.

### 6. Docs
architecture 6.6 (cleaning, capture, viewer table, tile policy, why intersecting generalised areas cannot narrow below one county), 6.4 E17 + duplicate-E14 fix; user/uploading (adding a coverage area; exporting GeoJSON from QGIS/ArcGIS; what others see); /pages/tiers note.

### 7. Decisions for the client (recommended default)
1. Coverage area prompted, not required. [prompted]
2. Grantees see only the generalised area. [yes]
3. Private datasets never drawn on the project overlay, even for members; counted. [yes]
4. Basemap: Census outlines by default; OSM tiles optional. [outlines]
5. Drawing: rectangle only in v1. [yes]
6. Minimum generalised area ~2,500 km². [yes]
7. Generalise the project's own study area. [yes, county default]
8. Block "exact" for sensitive taxa / confidential facilities. [not in v1; preview warns]
9. GeoJSON only (no shapefile/KML) in v1. [yes]

## Final revisions after the independent security and UX reviews (2026-11-20)
These override the sections above where they conflict.

### Privacy fixes (security review)
S1. Small areas generalise from ONE unit: below ~10 km across, use the county containing `representative_point()`, not the envelope of every county touched (a two-county envelope pins a site to the county line; a transect reveals its corridor). The union rule is kept only for genuinely large areas.
S2. Coastal/offshore sites: within the US bounding area, use the nearest county (≤50 km) before falling back to the 0.5° grid (barrier-island nests and seabird colonies otherwise get a coast-hugging cell).
S3. Minimum area: a precomputed, fixed partition of neighbouring-county clusters, each ≥2,500 km² measured on an equal-area projection (not degrees), instead of snapping a single small county outward (reversible). Same treatment for northern grid cells.
S4. Project study area: never `exact` unless every dataset in the project is Public+exact (re-checked on dataset saves); migration moves today's raw project `spatial` into the exact field and publishes the generalised one, blanking invalid text.
S5. Project overlay: when a project has any non-Public dataset, its Public+exact datasets are drawn at county level on the overlay; choosing `exact` for a dataset in such a project needs a confirmed warning.
S6. Robust parsing: size checked on raw text before json.loads; NaN/Infinity rejected (parse_constant); iterative walk with depth limit 3; finite numbers only (no numeric strings); hard cap 50,000 vertices (reject) before make_valid/union, then simplify to 5,000; re-check empty after make_valid; every exception becomes a validation error (today a deeply nested FeatureCollection gives a 500 and NaN vertices pass — confirmed).
S7. Validation order is depth then alphabetical: all limits and source handling live inside `rewi_generalize_spatial` (runs first), not in the later fields' own validators.
S8. `rewi_spatial_source`: on create, `upload` whenever `spatial` is given; `data`/`harvest` accepted only from internal/harvest contexts; never gates privacy logic.
S9. Tile guards set on the Leaflet map itself (ckanext-spatial's common map forces maxZoom 18 and ignores options); referrer `strict-origin` (OSM requires a Referer); county outlines served from the portal's own assets.
S10. Lowering precision or tier: warn that a previously public exact area may persist in external catalogues; tests that Solr bbox, DCAT and the overlay update at once; overlay never cached across changes; old activity snapshots never shown to outsiders with an old exact `spatial` (even if public_activity_stream_detail is turned on).
S11. Wording fix: `rewi_spatial_exact` is unindexed but present in stored validated_data_dict/data_dict (redacted on every path); the overlay helper must never use an unredacted search. Pages carrying the members' exact layer are Cache-Control private. Map popups/tooltips/layer names built as text, never HTML. Preview action takes no package id, reads no stored data, is size-limited.

### UX changes (UX review)
U1. Users only ever see "Study area" ("Project study area"); never coverage/spatial/envelope/generalised (Coverage is already an Insights page). Precision field renamed "Location detail shown to others": County (recommended) / State / Exact shape (Public datasets only).
U2. Placement depends on the data package type: Warehouse types show one collapsed line "We'll fill this in from your data once it passes validation. [Use my own area instead]"; "Other data" opens the widget, marked Recommended. Grouped in a fieldset "Where were the data collected?" right after Access, with the precision choice inside it, below the preview. No extra banner on /dataset/new; the dataset-page nudge for editors instead.
U3. Ways back: "Use the area from my data instead" (Warehouse types) and "Remove study area"; editors see the source ("Filled in from your validated data, last load 12 Oct 2026" / "Uploaded by your organization").
U4. Dataset map in the MAIN column under "Access & use", full width, ~240 px (180 px on phones); the sidebar keeps text only ("Study area: Eddy and Lea counties, NM").
U5. Multi-state areas: the preview says plainly what others will see ("one box covering your counties and everything between them"); client decision: one box per state/cluster instead of one big box.
U6. Text alternative and keyboard path: list of counties/states under the dataset map; a table (Dataset, Access, Shown at, States/counties) under the project map; upload and paste work without a mouse.
U7. Input tabs "Upload a file" / "Draw a box on the map" / "Paste GeoJSON (advanced, collapsed)"; reject messages link to "How to save your area as GeoJSON (QGIS, ArcGIS, Google Earth)"; specific messages (projection with the QGIS steps, too large, simplified, outside North America with "Swap and retry"); stage 1 keeps the user's input after a failed save.
U8. Preview: two labelled views "What <your organization> sees" / "What everyone else sees" plus a sentence naming the counties; recomputed when tier or precision change.
U9. Project overlay legibility: outlines (fill ≤0.1), tier by colour AND line style (Public solid navy, Restricted dashed orange, project area thick dotted grey), legend in the theme style, popups with linked title / access / "Shown at county level", notes "3 private datasets are not shown on this map." and "120 more datasets are not drawn; see the table below.", fit to data. A "Map" section in the project Overview with its own section link (today the map only appears when a project has facilities).
U10. Basemap: Census outlines with state labels and county names in popups, counties lazy-loaded; OSM tiles as an optional toggle where enabled; attribution "Boundaries: US Census Bureau". Outsider caption "Shown at county level to protect site locations"; members' exact layer "Exact shape – only members of <org> see this".
U11. Empty states: hide the map for visitors; editors "Add a study area so people can find this dataset by location."; Warehouse types not yet validated "Filled in when your data pass validation." Seed a few study areas so the maps can be checked.
U12. Docs: tiers.md "the coverage map" -> "the Coverage page under Insights"; uploading.md says "Study area" throughout, with before/after images of the preview.
