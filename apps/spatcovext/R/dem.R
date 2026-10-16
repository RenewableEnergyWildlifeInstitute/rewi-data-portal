# =============================================================================
# DEM-METRICS predictor module
# =============================================================================
#
# Footprint-scoped, per-feature SCALAR terrain metrics derived from a Digital
# Elevation Model (3DEP / CDEM via the existing elevation path). Every metric is
# computed WITHIN the facility footprint itself (no buffer), so this module emits
# BASE column names only (no `_<buffer>` suffix) and returns ONE ROW PER uid.
#
# Outputs (extract_dem_covariates):
#   elevation    mean elevation within the footprint (metres)
#   ruggedIndx   mean Terrain Ruggedness Index within the footprint (terra TRI)
#   facearea_ha  footprint area in hectares (pure geometry, no network)
#
# Deferred stubs (extract_ridge_valley): ridges50km / valley50km — see the note
# at the bottom of this file. Returned as NA pending a defined source.
#
# Part of the rewicov package (alongside R/extraction-logic.R), so the core helpers (fetch_raster_snippet,
# log_msg, retry_with_backoff) and the loaded packages (sf, terra) are available
# directly. Canonical CRS is EPSG:5070 (NAD83 / Conus Albers, equal-area/metres).
# =============================================================================

#' Compute footprint area in hectares (pure geometry, NO network)
#'
#' EPSG:5070 is equal-area, so `st_area()` yields true square metres regardless
#' of location. Features are reprojected to 5070 defensively and repaired with
#' `st_make_valid()` before measuring so a self-intersecting upload cannot throw.
#'
#' @param features sf object with a `uid` column (any CRS; 5070 assumed)
#' @return numeric vector of areas in hectares, one per feature (row order)
.footprint_area_ha <- function(features) {
  f <- tryCatch(sf::st_transform(features, sf::st_crs(5070)),
                error = function(e) features)
  f <- tryCatch(sf::st_make_valid(f), error = function(e) f)
  as.numeric(sf::st_area(f)) / 10000
}

#' Extract per-feature DEM scalar covariates (footprint-scoped)
#'
#' Returns one row per `uid` with mean elevation, mean Terrain Ruggedness Index
#' (TRI), and footprint area in hectares. `facearea_ha` is pure geometry and is
#' always populated (works fully offline). `elevation` / `ruggedIndx` require a
#' DEM fetch over the footprint extent via the existing elevation path
#' (`fetch_raster_snippet(., "elevation")`); if that fetch fails (offline,
#' endpoint down, Canadian AOI without a working DEM endpoint, etc.) they are
#' returned as NA while `facearea_ha` is still populated.
#'
#' Method: a single DEM is fetched over the union of all footprints (one network
#' round-trip for the whole batch), the TRI surface is derived on that metric
#' grid, then `terra::extract(..., fun = mean)` computes the footprint-mean of
#' each surface per polygon.
#'
#' @param features sf object (EPSG:5070 expected) with a `uid` column — the
#'   original facility footprints, NOT buffers.
#' @return data.frame(uid, elevation, ruggedIndx, facearea_ha), one row per uid,
#'   with NO buffer_scale column. Never throws.
#' @export
extract_dem_covariates <- function(features) {
  # --- guard rails --------------------------------------------------------
  if (is.null(features) || !inherits(features, "sf") || nrow(features) == 0) {
    log_msg("DEM metrics: no valid features supplied — returning empty frame.")
    return(data.frame(uid = character(0), elevation = numeric(0),
                      ruggedIndx = numeric(0), facearea_ha = numeric(0),
                      stringsAsFactors = FALSE))
  }
  if (is.null(features$uid)) {
    log_msg("DEM metrics: features lack a 'uid' column — synthesising one.")
    features$uid <- paste0("feature_", seq_len(nrow(features)))
  }

  log_msg("=== DEM metrics: ", nrow(features), " footprint(s) ===")

  # --- facearea_ha: pure geometry, always available -----------------------
  area_ha <- tryCatch(.footprint_area_ha(features), error = function(e) {
    log_msg("  WARNING: footprint area computation failed: ", e$message)
    rep(NA_real_, nrow(features))
  })

  out <- data.frame(uid = features$uid,
                    elevation = NA_real_,
                    ruggedIndx = NA_real_,
                    facearea_ha = area_ha,
                    stringsAsFactors = FALSE)

  # --- elevation / ruggedIndx: require a DEM ------------------------------
  # Ensure the footprints are in the canonical metric CRS before extraction so
  # the TRI surface and the polygons share a planar grid.
  feats_5070 <- tryCatch(sf::st_transform(features, sf::st_crs(5070)),
                         error = function(e) features)

  # Fetch one DEM covering the union of all footprints (single round-trip).
  aoi <- tryCatch(
    sf::st_sf(geometry = sf::st_union(sf::st_make_valid(feats_5070))),
    error = function(e) feats_5070)

  dem_res <- tryCatch(
    fetch_raster_snippet(aoi, "elevation"),
    error = function(e) {
      log_msg("  DEM fetch threw: ", e$message)
      list(raster = NULL, error = e$message)
    })

  dem_raster <- if (is.list(dem_res)) dem_res$raster else dem_res
  if (is.null(dem_raster)) {
    err <- if (is.list(dem_res)) dem_res$error else "unknown"
    log_msg("  DEM unavailable (", err %||% "unknown",
            ") — elevation/ruggedIndx set NA; facearea_ha retained.")
    return(out)
  }

  # Elevation surface = first band; derive TRI on the same metric grid.
  dem <- tryCatch(dem_raster[[1]], error = function(e) dem_raster)

  tri <- tryCatch(
    terra::terrain(dem, v = "TRI"),
    error = function(e) {
      log_msg("  WARNING: terra::terrain(v='TRI') failed: ", e$message,
              " — ruggedIndx set NA.")
      NULL
    })

  # Footprint-mean of each surface. terra::extract preserves input row order via
  # the ID column, so results align with feats_5070 (and thus `out`).
  feat_vect <- tryCatch(terra::vect(feats_5070), error = function(e) NULL)
  if (is.null(feat_vect)) {
    log_msg("  WARNING: could not vectorise footprints — elevation/ruggedIndx NA.")
    return(out)
  }

  out$elevation <- tryCatch({
    stats <- terra::extract(dem, feat_vect, fun = mean, na.rm = TRUE)
    stats[[2]]
  }, error = function(e) {
    log_msg("  WARNING: elevation extraction failed: ", e$message)
    rep(NA_real_, nrow(out))
  })

  if (!is.null(tri)) {
    out$ruggedIndx <- tryCatch({
      stats <- terra::extract(tri, feat_vect, fun = mean, na.rm = TRUE)
      stats[[2]]
    }, error = function(e) {
      log_msg("  WARNING: ruggedIndx extraction failed: ", e$message)
      rep(NA_real_, nrow(out))
    })
  }

  log_msg("=== DEM metrics complete — ", nrow(out), " row(s); ",
          sum(!is.na(out$elevation)), " with elevation, ",
          sum(!is.na(out$facearea_ha)), " with facearea_ha ===")
  out
}

# Null-coalescing helper (local; avoids depending on rlang's %||%).
`%||%` <- function(a, b) if (is.null(a)) b else a

# ---------------------------------------------------------------------------
# ridges50km / valley50km — DEFERRED STUB
# ---------------------------------------------------------------------------
#
# CSV definition: "within 50 km of major ridges/valleys mapped using DEM"
# (yes/no), sourced to a generic ScienceBase DEM catalog item — no concrete
# ridge/valley vector or landform product is specified.
#
# Research finding: there is no clean, ready-to-download continental North
# American "major ridges" / "major valleys" layer. The standard route is to
# classify a DEM into geomorphons (10 landform classes incl. `ridge` and
# `valley`) using GRASS r.geomorphon, WhiteboxTools, or ArcGIS Pro's Geomorphon
# Landforms tool, then define "major" via a threshold and measure whether each
# facility lies within 50 km of such features. That is a heavy CONTINENTAL-scale
# extraction (needs a DEM mosaic extending 50 km beyond every AOI, a geomorphon
# pass, a "major" definition, and a proximity test) and depends on subjective
# thresholds — out of scope to build here.
#
# RECOMMENDATION: DEFER. A source/definition decision is required before this
# can be implemented (which DEM/resolution, how "major" is defined, and whether
# a precomputed ridge/valley layer should be shipped with the app). Until then
# these are returned as NA so the pipeline stays unblocked.

#' Ridge/valley proximity covariates — DEFERRED NA STUB
#'
#' Returns NA for both metrics pending a defined source (see the block comment
#' above). Kept as a separate entry point so a real implementation can slot in
#' without touching `extract_dem_covariates`.
#'
#' @param features sf object with a `uid` column
#' @return data.frame(uid, ridges50km, valley50km) — all NA. Never throws.
#' @export
extract_ridge_valley <- function(features) {
  uids <- if (!is.null(features) && !is.null(features$uid)) {
    features$uid
  } else if (!is.null(features) && inherits(features, "sf")) {
    paste0("feature_", seq_len(nrow(features)))
  } else {
    character(0)
  }
  log_msg("DEM ridge/valley: DEFERRED — returning NA for ", length(uids),
          " feature(s) (no defined source; see R/dem.R).")
  data.frame(uid = uids,
             ridges50km = rep(NA, length(uids)),
             valley50km = rep(NA, length(uids)),
             stringsAsFactors = FALSE)
}
