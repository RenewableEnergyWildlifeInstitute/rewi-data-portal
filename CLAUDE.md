# spatCovExt

R Shiny app for extracting spatial covariates from uploaded spatial files (KMZ, SHP, GeoJSON).

## Project Structure
- `src/extraction-logic.R` — Core pipeline: ingestion, API calls, extraction, NLCD year resolution
- `src/app.R`, `src/ui.R`, `src/server.R` — Shiny app; run via `shiny::runApp("src")` from project root
- `src/requirements.R` — Package dependencies
- `src/setup.R` — Dev convenience: sources requirements.R and sets REWI InfoSci path
- `data/example/test_poly.kml` — 7 MULTIPOLYGON features in western NC (used by all tests)
- `data/nwtd/` — NWTD dataset (CSV + GeoJSON)
- `tests/` — Test scripts; run via `Rscript tests/run_all.R [unit|integration|api|all]`
  - `tests/unit/` — Buffer/geometry/raster logic tests
  - `tests/integration/` — Full pipeline tests (hit USGS/NRCan APIs)
  - `tests/api/` — Raw WCS endpoint probes (no extraction-logic dependency)

## Running
- R 4.4.0 at `C:\Program Files\R\R-4.4.0\bin\Rscript.exe`
- Entry point: `src/shiny-app/app.R` (sources from project root)

## API Endpoints
- US Elevation: `terrainr::get_tiles(services = "elevation")` — USGS 3DEP
- US Land Cover: MRLC WCS 1.0.0 (NOT 2.0.1 — axis label bugs)
  - URL pattern: `https://www.mrlc.gov/geoserver/mrlc_display/NLCD_{year}_Land_Cover_L48/wcs`
  - Available years: 2001, 2004, 2006, 2008, 2011, 2013, 2016, 2019, 2021
  - `dmsdata.cr.usgs.gov` annual endpoints (1985-2023) return 404; do not use
- Canadian Elevation: NRCan WCS at `maps.geogratis.gc.ca/wcs/cdem_en`
- Canadian land cover, hydro, structures, transportation: WCS endpoints unverified

## NLCD Temporal Comparison
- Users supply a reference year and select "pre" and/or "post" direction
- `resolve_nlcd_years()` maps the reference year to the nearest available NLCD year(s)
- Prefetch stores results as `landcover_pre` / `landcover_post` keys in `values$prefetched`
- The pipeline is key-driven: `is_categorical_dataset()`, `dataset_label()`, extraction, and overlay code all dispatch on these keys — no structural changes needed downstream
- Cache keys include the NLCD year (`landcover_2008` vs `landcover_2021`) to avoid collisions
- When no direction is selected, falls back to single NLCD 2021 fetch (backward compatible)

## Key Patterns
- Always `st_zm(drop=TRUE)` before geometry operations on KML/KMZ data
- Country boundaries cached at module load via `rnaturalearth`
- terrainr may return multiple tiles; use `terra::merge` not `rast()`
- WCS responses need content-type validation (XML errors with HTTP 200)
- Adding new dataset variants: use `dataset_label()` and `is_categorical_dataset()` / `is_vector_dataset()` as dispatch points — the rest of the pipeline picks up new keys automatically
