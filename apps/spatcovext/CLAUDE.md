# rewicov (formerly spatCovExt)

R package for extracting spatial covariates around sites (KMZ, SHP, GeoJSON
uploads, clicked points, drawn footprints). It is shared by three consumers in
the REWI data portal (architecture.md 10.5 and 10.6):

- the covariate extractor Shiny app (`inst/app`, hosted at `/apps/covariates/`);
- the R25 solar camera-trap simulator (`../solar-camtrap-sim`);
- the r-batch jobs (`../jobs`: `covariates_refresh.R`, `fit_sim_model.R`).

## Project Structure
- `R/extraction-logic.R` and the former `src/modules/*.R` (`cec_landcover.R`,
  `climate.R`, `dem.R`, `hydro_area.R`, `nlcd_landcover.R`, `proximity.R`,
  `regions.R`): the extraction pipeline. Exported names and signatures are
  unchanged from the sourced scripts.
- `R/site_covariates.R`: `site_covariates()` (one wide row per site, named as
  in `data/example/predictor_definitions.csv`) and its per-site disk cache.
- `R/sim_model.R`: the simulation model (design, release rule, GLMM fit,
  extrapolation flag, prediction). `R/warehouse_jobs.R`: the r-batch jobs.
  `R/db.R`: Warehouse connections from `REWI_WH_*_URL`.
- `R/theme.R`: `rewi_bs_theme()` (REWI tokens) and `healthz_response()`.
- `R/zzz.R`: package state and the cache directory (`REWICOV_CACHE_DIR`,
  default `/cache`, falling back to a session temp dir when not writable).
- `inst/app/`: `app.R`, `ui.R`, `server.R`; they call `library(rewicov)`.
- `tests/testthat/`: offline suite; `test-integration-*.R`, `test-api-*.R` and
  raster-downloading unit tests skip unless `REWICOV_NETWORK_TESTS=true`.
- `data/example/test_poly.kml` (7 MULTIPOLYGON features in western NC),
  `test_pts.geojson`, `predictor_definitions.csv`; `data/nwtd/` (not shipped
  in the image).
- `dev/setup.R`: `pkgload::load_all()` for interactive work.

## Running
- R 4.3.3. Packages come from `renv.lock` (Posit Package Manager snapshot).
- Docker (preferred; the base image is `rewi/r-geo:4.3.3` from `../r-geo`):
  - `docker build --target test apps/spatcovext` runs the offline test suite;
  - `docker build -t rewi/spatcovext apps/spatcovext` builds the app image
    (plain `shiny::runApp` on port 3838, `GET /healthz`).
- Locally: `Rscript -e 'testthat::test_local()'` from this directory, or
  `shiny::runApp(system.file("app", package = "rewicov"))` after installing.
- Regenerate `NAMESPACE` and `man/` with `roxygen2::roxygenise()` after
  changing roxygen comments.

## API Endpoints
- US Elevation: `terrainr::get_tiles(services = "elevation")` — USGS 3DEP
- US Land Cover: MRLC WCS 1.0.0 (NOT 2.0.1 — axis label bugs)
  - URL pattern: `https://www.mrlc.gov/geoserver/mrlc_display/NLCD_{year}_Land_Cover_L48/wcs`
  - Available years: 2001, 2004, 2006, 2008, 2011, 2013, 2016, 2019, 2021
  - `dmsdata.cr.usgs.gov` annual endpoints (1985-2023) return 404; do not use
- Canadian Elevation: NRCan WCS at `maps.geogratis.gc.ca/wcs/cdem_en`
- CEC NALCMS land cover only covers about 41.7 N and north, so
  `site_covariates()` uses NLCD for US land cover.

## NLCD Temporal Comparison
- Users supply a reference year and select "pre" and/or "post" direction
- `resolve_nlcd_years()` maps the reference year to the nearest available NLCD year(s)
- Prefetch stores results as `landcover_pre` / `landcover_post` keys in `values$prefetched`
- The pipeline is key-driven: `is_categorical_dataset()`, `dataset_label()`, extraction, and overlay code all dispatch on these keys — no structural changes needed downstream
- Cache keys include the NLCD year (`landcover_2008` vs `landcover_2021`) to avoid collisions
- When no direction is selected, falls back to single NLCD 2021 fetch (backward compatible)

## Key Patterns
- Always `st_zm(drop=TRUE)` before geometry operations on KML/KMZ data
- Session caches (country boundaries, coastline...) live in `.rewicov_state`,
  because a package namespace is locked after loading (no `<<-` to globals)
- terrainr may return multiple tiles; use `terra::merge` not `rast()`
- WCS responses need content-type validation (XML errors with HTTP 200)
- Adding new dataset variants: use `dataset_label()` and `is_categorical_dataset()` / `is_vector_dataset()` as dispatch points — the rest of the pipeline picks up new keys automatically
- Changing `site_covariates()` columns or their meaning: bump
  `SITE_COVARIATES_VERSION` so cached rows are recomputed
