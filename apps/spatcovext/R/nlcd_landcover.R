# =============================================================================
# NLCD LAND-COVER AREA-METRIC module
# =============================================================================
#
# Translates the per-class hectare-area / aggregate / dominant-class metrics
# that R/cec_landcover.R computes for the CEC NALCMS 2020 raster so
# that the SAME metrics can be computed from the yearly NLCD land-cover raster
# already fetched by the "Land Cover (NLCD)" variable path in
# R/extraction-logic.R (fetch_raster_snippet(dataset = "landcover")).
#
# This module does NOT fetch anything and is NOT a separate predictor: it is
# folded into the existing NLCD variable. The supervisor calls the extract
# functions below on whichever NLCD raster(s) were prefetched — the single
# `landcover` raster, or the `landcover_pre` / `landcover_post` rasters produced
# by the reference-year comparison. A per-direction suffix ("pre"/"post") is
# threaded into the BASE column names so the supervisor pivot yields
# forest_pre_400 / forest_post_400 (and plain forest_400 when no direction).
#
# NLCD LEGEND -> AGGREGATES. NLCD uses different class codes than CEC's 1..19,
# so the raw codes are emitted as their own `nlcd_<code>` columns and the
# CSV-defined aggregate names are cross-walked from the NLCD legend:
#   11 Open Water            41 Deciduous Forest      81 Pasture/Hay
#   12 Perennial Ice/Snow    42 Evergreen Forest      82 Cultivated Crops
#   21 Developed, Open       43 Mixed Forest          90 Woody Wetlands
#   22 Developed, Low        51 Dwarf Scrub (AK)      95 Emergent Herb. Wetlands
#   23 Developed, Medium     52 Shrub/Scrub
#   24 Developed, High       71 Grassland/Herbaceous
#   31 Barren Land           72/73/74 Sedge/Lichen/Moss (AK)
#
#   conifer    = 42                     (needleleaf / evergreen; cf. CEC V1+V2)
#   deciduous  = 41                     (cf. CEC V3+V4+V5)
#   mixf       = 43                     (cf. CEC V6)
#   forest     = 41 + 42 + 43           (cf. CEC V1..V6)
#   shrub      = 51 + 52                (cf. CEC V7+V8)
#   grass      = 71 + 72 + 73 + 74      (cf. CEC V9+V10)
#   barren     = 31                     (cf. CEC V11+V12+V13+V16)
#   crop       = 82                     (cropland only; cf. CEC V15)
#   agricgrass = grass + 81 + 82        (grassland + pasture/hay + cropland)
#   urban      = 21 + 22 + 23 + 24      (cf. CEC V17)
#   water      = 11                     (cf. CEC V18)
#   wetland    = 90 + 95                (cf. CEC V14)
#   ice        = 12                     (cf. CEC V19)
#
# Pasture/Hay (81) is folded into `agricgrass` (agricultural grass + cropland),
# not into `crop`, so `crop` stays cropland-only to match the CEC definition.
#
# AREA MATH: identical to the CEC module. The NLCD raster arrives on the
# canonical EPSG:5070 (NAD83 Conus Albers) equal-area grid at native 30 m
# (see fetch_raster_snippet: RESX/RESY=30, CRS=EPSG:5070), so every cell is
# 30 m x 30 m = 0.09 ha. Per-class area within a buffer = (cell count) x
# cell_ha via terra::freq() on the crop+mask of each buffer polygon. ALL areas
# are reported in HECTARES.
#
# COLUMN CONTRACT: BASE column names only (nlcd_41, forest, ...), optionally
# with a "_<direction>" suffix; the supervisor pivot appends "_<buffer>".
#
# Part of the rewicov package (alongside R/extraction-logic.R), so it may call the shared helper
# log_msg() directly.
# ---------------------------------------------------------------------------

# NLCD class codes present across CONUS + Alaska, and the columns they map to.
NLCD_CLASS_CODES <- c(11L, 12L, 21L, 22L, 23L, 24L, 31L, 41L, 42L, 43L,
                      51L, 52L, 71L, 72L, 73L, 74L, 81L, 82L, 90L, 95L)
NLCD_CLASS_COLS  <- paste0("nlcd_", NLCD_CLASS_CODES)

# Aggregate memberships (NLCD class codes), cross-walked from the CSV aggregates.
NLCD_AGGREGATES <- list(
  conifer    = 42L,
  deciduous  = 41L,
  mixf       = 43L,
  forest     = c(41L, 42L, 43L),
  shrub      = c(51L, 52L),
  grass      = c(71L, 72L, 73L, 74L),
  barren     = 31L,
  crop       = 82L,
  agricgrass = c(71L, 72L, 73L, 74L, 81L, 82L),
  urban      = c(21L, 22L, 23L, 24L),
  water      = 11L,
  wetland    = c(90L, 95L),
  ice        = 12L
)

# Dominance classes for the scalar `landcover` label (largest buffer). Mirrors
# the CEC dominance set {forest, agricgrass, shrub, barren, urban}; "mixed" is
# the fallback when no single class exceeds the threshold.
NLCD_DOMINANCE <- list(
  forest     = c(41L, 42L, 43L),
  agricgrass = c(71L, 72L, 73L, 74L, 81L, 82L),
  shrub      = c(51L, 52L),
  barren     = 31L,
  urban      = c(21L, 22L, 23L, 24L)
)

# Fraction of classified buffer area a dominance class must exceed to name it.
NLCD_DOMINANCE_THRESHOLD <- 0.55

#' Append a direction suffix ("pre"/"post") to a base metric name
#'
#' `.nlcd_suf("forest", "pre")` -> "forest_pre"; `.nlcd_suf("forest", NULL)` ->
#' "forest". The supervisor pivot later appends the "_<buffer>" suffix.
#'
#' @param base Character base column name.
#' @param suffix Character direction ("pre"/"post") or NULL/"" for none.
#' @return Character suffixed name.
.nlcd_suf <- function(base, suffix = NULL) {
  if (is.null(suffix) || !nzchar(suffix)) base else paste0(base, "_", suffix)
}

#' Hectares per cell for an NLCD raster, guarding on the CRS linear unit
#'
#' The m^2 -> ha divide-by-1e4 is only valid when the raster's coordinates are
#' in metres. This resolves the CRS linear unit (terra::linearUnits() returns
#' metres per linear unit, and 0 for angular lon/lat CRSs) and:
#'   * metres  -> prod(res)/1e4 as usual;
#'   * feet (or any other non-metre linear unit) -> WARNS, then converts using
#'     the unit's metre factor: cell_m2 = prod(res) * factor^2 (feet = 0.3048);
#'   * degrees (angular / no linear unit) -> ERRORS, because cell area is not
#'     constant and no linear->area conversion is valid; the raster must be
#'     reprojected to an equal-area metric CRS (e.g. EPSG:5070) first.
#'
#' @param r SpatRaster.
#' @return Numeric hectares per cell (NA only if the resolution is unavailable).
nlcd_cell_ha <- function(r) {
  rs <- tryCatch(terra::res(r), error = function(e) c(NA_real_, NA_real_))
  if (any(is.na(rs))) return(NA_real_)

  lu <- tryCatch(terra::linearUnits(r), error = function(e) NA_real_)
  if (is.na(lu) || lu == 0) {
    stop("NLCD area: raster CRS is angular (degrees) or has no linear unit; ",
         "cannot convert cell size to hectares. Reproject to an equal-area ",
         "metric CRS (e.g. EPSG:5070) before extraction.")
  }

  # Cell area in the CRS's native squared unit; rescale to m^2 only when the
  # linear unit is not metres, applying the detected metre factor (feet=0.3048).
  cell_m2 <- prod(rs)
  if (!isTRUE(all.equal(lu, 1))) {
    warning(sprintf(paste0("NLCD area: raster linear unit is not metres ",
                           "(%.6g m per unit, e.g. feet = 0.3048); rescaling ",
                           "cell area by %.6g^2 before converting to hectares."),
                    lu, lu))
    cell_m2 <- cell_m2 * lu^2
  }
  cell_m2 / 1e4
}

#' Per-class hectare areas for an NLCD categorical raster crop
#'
#' Counts cells of each NLCD class in a (already crop+masked) SpatRaster and
#' converts counts to hectares using the raster's own cell size. Classes absent
#' from the crop (and any NoData / out-of-legend value) are returned as 0.
#'
#' @param r SpatRaster (categorical, EPSG:5070). May be NULL.
#' @param cell_ha Numeric hectares per cell. If NULL, derived via nlcd_cell_ha()
#'   (which guards on the CRS linear unit: warns for feet, errors for degrees).
#' @return Named numeric vector over NLCD_CLASS_COLS (hectares).
nlcd_class_areas_ha <- function(r, cell_ha = NULL) {
  areas <- stats::setNames(rep(0, length(NLCD_CLASS_COLS)), NLCD_CLASS_COLS)
  if (is.null(r)) return(areas)

  if (is.null(cell_ha)) cell_ha <- nlcd_cell_ha(r)
  if (is.na(cell_ha) || cell_ha <= 0) return(areas)

  fr <- tryCatch(terra::freq(r, bylayer = FALSE), error = function(e) NULL)
  if (is.null(fr) || nrow(fr) == 0) return(areas)

  vals <- suppressWarnings(as.integer(as.character(fr$value)))
  for (i in seq_len(nrow(fr))) {
    v <- vals[i]
    if (!is.na(v) && v %in% NLCD_CLASS_CODES) {
      col <- paste0("nlcd_", v)
      areas[[col]] <- areas[[col]] + fr$count[i] * cell_ha
    }
  }
  areas
}

#' Compute the named aggregate areas from an NLCD per-class hectare vector
#' @param a Named numeric vector over NLCD_CLASS_COLS (hectares)
#' @return Named numeric vector over names(NLCD_AGGREGATES) (hectares)
nlcd_aggregate_areas <- function(a) {
  vapply(NLCD_AGGREGATES,
         function(codes) sum(a[paste0("nlcd_", codes)], na.rm = TRUE),
         numeric(1))
}

#' Extract per-buffer NLCD class + aggregate areas (LONG data.frame)
#'
#' For each buffer scale and feature, crops + masks the NLCD land-cover raster to
#' the buffer polygon and computes the area (hectares) of every NLCD class plus
#' the cross-walked aggregates. Mirrors extract_cec_covariates(). Emits BASE
#' column names only (optionally direction-suffixed); the supervisor pivot
#' appends "_<buffer>".
#'
#' @param buffers Named list of sf objects (one per buffer scale).
#' @param raster_obj SpatRaster (categorical, EPSG:5070) or NULL.
#' @param suffix Optional direction tag ("pre"/"post") folded into every metric
#'   base name. NULL/"" for the single-year (no-comparison) case.
#' @return LONG data.frame: uid, buffer_scale, nlcd_<code>..., aggregates (all
#'   hectares, base names suffixed by `suffix`). NULL if raster_obj is NULL.
#' @export
extract_nlcd_area_covariates <- function(buffers, raster_obj, suffix = NULL) {
  if (is.null(raster_obj)) {
    log_msg("NLCD area: no raster — skipping per-buffer extraction.")
    return(NULL)
  }
  if (is.null(buffers) || length(buffers) == 0) return(NULL)

  tag <- if (is.null(suffix) || !nzchar(suffix)) "" else paste0(" (", suffix, ")")
  log_msg("Extracting NLCD land-cover class areas", tag, " across ",
          length(buffers), " buffer scale(s) ...")

  r_crs   <- terra::crs(raster_obj)
  cell_ha <- nlcd_cell_ha(raster_obj)
  class_out <- vapply(NLCD_CLASS_COLS, .nlcd_suf, character(1), suffix = suffix)
  agg_out   <- vapply(names(NLCD_AGGREGATES), .nlcd_suf, character(1), suffix = suffix)
  n_scales  <- length(buffers)

  bufs_proj <- lapply(buffers, function(buf) sf::st_transform(buf, sf::st_crs(r_crs)))

  results_list <- list()
  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_proj <- bufs_proj[[scale]]

    # Pre-crop to the union of all features at this scale (cheap window).
    buf_union <- tryCatch(sf::st_union(buf_proj), error = function(e) NULL)
    r_scale <- tryCatch({
      rc <- terra::crop(raster_obj, terra::vect(buf_union))
      terra::mask(rc, terra::vect(buf_union))
    }, error = function(e) {
      log_msg("    WARNING: pre-crop failed, using full raster: ", e$message)
      raster_obj
    })

    scale_rows <- vector("list", nrow(buf_proj))
    for (fi in seq_len(nrow(buf_proj))) {
      feat <- buf_proj[fi, ]
      uid  <- feat$uid

      feat_vect <- terra::vect(feat)
      r_crop <- tryCatch({
        rc <- terra::crop(r_scale, feat_vect)
        terra::mask(rc, feat_vect)
      }, error = function(e) {
        log_msg("    WARNING: crop/mask failed for ", uid, ": ", e$message)
        NULL
      })

      c_areas <- nlcd_class_areas_ha(r_crop, cell_ha)
      agg     <- nlcd_aggregate_areas(c_areas)

      row <- data.frame(uid = uid, buffer_scale = as.numeric(scale),
                        stringsAsFactors = FALSE)
      for (k in seq_along(NLCD_CLASS_COLS)) row[[class_out[k]]] <- unname(c_areas[[NLCD_CLASS_COLS[k]]])
      for (k in seq_along(agg_out))         row[[agg_out[k]]]   <- unname(agg[[k]])
      scale_rows[[fi]] <- row
    }

    results_list[[scale]] <- dplyr::bind_rows(scale_rows)
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- dplyr::bind_rows(results_list)
  log_msg("NLCD area extraction", tag, " complete — ", nrow(out), " rows, ",
          length(class_out) + length(agg_out), " metric columns.")
  out
}

#' Determine the dominant aggregated NLCD land-cover class within the largest buffer
#'
#' Using the largest buffer (12 km by default), computes the area of each
#' dominance class {forest, agricgrass, shrub, barren, urban} as a fraction of
#' the total classified buffer area. If the largest exceeds 55 %, `landcover`
#' (optionally direction-suffixed) is that class name; otherwise "mixed".
#' Features with no classified data get NA. Mirrors extract_cec_dominant().
#'
#' @param buffers Named list of sf objects (uses "12000" if present, else the
#'   largest scale).
#' @param raster_obj SpatRaster (categorical, EPSG:5070) or NULL.
#' @param suffix Optional direction tag ("pre"/"post") folded into the column
#'   name (landcover_pre / landcover_post). NULL/"" for plain `landcover`.
#' @return data.frame(uid, `landcover[_suffix]`) — one row per feature. NULL if
#'   raster_obj is NULL.
#' @export
extract_nlcd_dominant <- function(buffers, raster_obj, suffix = NULL) {
  if (is.null(raster_obj)) {
    log_msg("NLCD area: no raster — skipping dominant-class extraction.")
    return(NULL)
  }
  if (is.null(buffers) || length(buffers) == 0) return(NULL)

  scale_key <- if ("12000" %in% names(buffers)) "12000" else {
    nums <- suppressWarnings(as.numeric(names(buffers)))
    names(buffers)[which.max(nums)]
  }
  buf <- buffers[[scale_key]]
  col <- .nlcd_suf("landcover", suffix)
  log_msg("Extracting NLCD dominant class (", col, ") within the ", scale_key,
          " m buffer ...")

  r_crs    <- terra::crs(raster_obj)
  buf_proj <- sf::st_transform(buf, sf::st_crs(r_crs))
  cell_ha  <- nlcd_cell_ha(raster_obj)
  dom_names <- names(NLCD_DOMINANCE)

  rows <- vector("list", nrow(buf_proj))
  for (fi in seq_len(nrow(buf_proj))) {
    feat <- buf_proj[fi, ]
    uid  <- feat$uid

    feat_vect <- terra::vect(feat)
    r_crop <- tryCatch({
      rc <- terra::crop(raster_obj, feat_vect)
      terra::mask(rc, feat_vect)
    }, error = function(e) NULL)

    c_areas   <- nlcd_class_areas_ha(r_crop, cell_ha)
    total_ha  <- sum(c_areas, na.rm = TRUE)

    label <- NA_character_
    if (total_ha > 0) {
      dom_ha <- vapply(NLCD_DOMINANCE,
                       function(codes) sum(c_areas[paste0("nlcd_", codes)], na.rm = TRUE),
                       numeric(1))
      shares <- dom_ha / total_ha
      top    <- which.max(shares)
      label  <- if (shares[top] > NLCD_DOMINANCE_THRESHOLD) dom_names[top] else "mixed"
    }
    row <- data.frame(uid = uid, stringsAsFactors = FALSE)
    row[[col]] <- label
    rows[[fi]] <- row
  }

  out <- dplyr::bind_rows(rows)
  log_msg("NLCD dominant-class extraction complete — ", nrow(out), " feature(s).")
  out
}
