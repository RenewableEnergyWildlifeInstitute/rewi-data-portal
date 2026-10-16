# =============================================================================
# CEC NALCMS 2020 LAND-COVER predictor module
# =============================================================================
#
# A SEPARATE, ADDITIONAL land-cover source alongside the yearly NLCD path in
# R/extraction-logic.R. This module never touches the NLCD path; the
# supervisor presents it as its own "CEC NALCMS 2020" UI subsection.
#
# PRODUCT: North American Land Cover 2020, 30 m (Landsat), from the Commission
# for Environmental Cooperation (CEC) North American Land Change Monitoring
# System (NALCMS). A single harmonised 19-class land-cover raster covering
# Canada, Mexico and the conterminous US (2019 over CONUS, 2021 over Alaska).
#   http://www.cec.org/north-american-environmental-atlas/land-cover-30m-2020/
#
# CLASS CODES -> COLUMNS. The raster stores integer class codes 1..19 which map
# directly to the CSV variables V1..V19 (predictor_definitions.csv rows
# V1_xxxx..V19_xxxx). Verified against the NALCMS legend / Google Earth Engine
# class table:
#   1  Temperate/sub-polar needleleaf forest      11 Sub-polar shrubland-lichen-moss
#   2  Sub-polar taiga needleleaf forest          12 Sub-polar grassland-lichen-moss
#   3  Trop/sub-trop broadleaf evergreen forest   13 Sub-polar barren-lichen-moss
#   4  Trop/sub-trop broadleaf deciduous forest   14 Wetland
#   5  Temperate broadleaf deciduous forest       15 Cropland
#   6  Mixed forest                               16 Barren lands
#   7  Trop/sub-trop shrubland                    17 Urban and built-up
#   8  Temperate/sub-polar shrubland              18 Water
#   9  Trop/sub-trop grassland                    19 Snow and ice
#   10 Temperate/sub-polar grassland
#
# AGGREGATES (per predictor_definitions.csv):
#   conifer    = V1 + V2
#   deciduous  = V3 + V4 + V5
#   mixf       = V6
#   forest     = V1..V6
#   shrub      = V7 + V8
#   grass      = V9 + V10
#   barren     = V11 + V12 + V13 + V16
#   crop       = V15
#   agricgrass = grass + crop = V9 + V10 + V15
#
# NOTE ON urban_12 / water_12: the CSV rows urban_12 and water_12 are simply V17
# and V18 at the 12 km buffer. After the supervisor pivots this module's LONG
# output they already exist as V17_12000 / V18_12000, so this module does NOT
# emit separate urban_12 / water_12 columns.
#
# COLUMN CONTRACT: BASE column names only, NO buffer suffix. The supervisor
# pivot appends the meter suffix uniformly (V1 -> V1_400/V1_1600/V1_3000/
# V1_12000, forest -> forest_400 ...). All areas are HECTARES.
#
# AREA MATH: the raster is read/reprojected onto the canonical EPSG:5070 (NAD83
# Conus Albers) equal-area grid at native 30 m, so every cell is exactly
# 30 m x 30 m = 900 m2 = 0.09 ha. Per-class area within a buffer = (cell count
# of that class) x cell_ha, computed with terra::freq() on the crop+mask of each
# buffer polygon (same crop+mask approach as extract_landscape_metrics()).
#
# ---------------------------------------------------------------------------
# DATA SOURCE / WINDOWED ACCESS (verified 2026-07)
# ---------------------------------------------------------------------------
# Windowed true-value access to the CEC NALCMS raster is fetched via GDAL
# `/vsicurl/` from a cloud-optimised GeoTIFF (COG), cropping to the AOI window
# so only the HTTP byte-ranges covering the AOI are downloaded (never the
# continent). Endpoints are tried in order (see CEC_NALCMS_ENDPOINTS):
#
#   1. NRCan datacube COG (VERIFIED WORKING): a 512x512 internally-tiled COG in
#      EPSG:3979, opens in <1 s and crops cleanly, carrying the identical NALCMS
#      19-class codes. Covers Canada and the northern US border (min lat ~41.7N).
#      /vsicurl/https://datacube-prod-data-public.s3.ca-central-1.amazonaws.com/
#        store/land/landcover/landcover-2020-classification.tif
#
#   2. CEC per-region GeoTIFF (best-effort, OPT-IN via allow_bulk_download):
#      the official CEC download. Distributed only as DEFLATE-compressed zipped
#      GeoTIFFs, which are NOT randomly seekable — a windowed `/vsizip//vsicurl/`
#      read must stream-decompress most of a ~1 GB entry, so it is slow and
#      disabled by default. Included so a covered-but-slow US read is possible
#      when the caller explicitly opts in.
#
# Sources investigated and rejected (documented for maintainers):
#   * CEC official ArcGIS tiled ImageServer
#     (tiledimageservices7.arcgis.com/.../NA_NALCMS_landcover_2020v2_30m):
#     capabilities = "Image,TilesOnly" — exportImage/colormap/legend all return
#     "Invalid URL"; only /tile/{z}/{y}/{x} works, returning LERC2D blobs that
#     this GDAL build cannot decode (MRF+LERC -> "Error decoding Lerc").
#   * SonomaMap dynamic ImageServer exportImage: works windowed but its source
#     is a 3-band RGB *composite* (legendType "RGB Composite", empty colormap)
#     rendered with a palette that differs from the authoritative one, so it
#     cannot be reliably decoded back to class codes.
#
# GRACEFUL DEGRADATION: if no endpoint covers the AOI (e.g. a CONUS AOI with
# only the COG enabled) or the network is unreachable, fetch_cec_landcover()
# returns list(raster = NULL, error = <chr>) and the extract functions return
# NA/empty results — exceptions never escape.
#
# This module is part of the rewicov package (alongside R/extraction-logic.R), so it may call the
# shared helpers log_msg(), retry_with_backoff(), cache_path_for(),
# read_cached_raster() and is_aoi_in_canada() directly.
# ---------------------------------------------------------------------------

# CEC NALCMS class codes and the V-column names they map to (1..19 -> V1..V19).
CEC_NALCMS_CODES <- 1:19
CEC_NALCMS_V_COLS <- paste0("V", CEC_NALCMS_CODES)

# Aggregate memberships (class codes), per predictor_definitions.csv.
CEC_NALCMS_AGGREGATES <- list(
  conifer    = c(1, 2),
  deciduous  = c(3, 4, 5),
  mixf       = c(6),
  forest     = c(1, 2, 3, 4, 5, 6),
  shrub      = c(7, 8),
  grass      = c(9, 10),
  barren     = c(11, 12, 13, 16),
  crop       = c(15),
  agricgrass = c(9, 10, 15)
)

# Dominance classes for the scalar `landcover` output (12 km buffer). "mixed" is
# the fallback when no single class exceeds the threshold, so it is not itself a
# set of codes. `urban` is V17.
CEC_NALCMS_DOMINANCE <- list(
  forest     = c(1, 2, 3, 4, 5, 6),
  agricgrass = c(9, 10, 15),
  shrub      = c(7, 8),
  barren     = c(11, 12, 13, 16),
  urban      = c(17)
)

# Fraction of buffer area a dominance class must exceed to name the buffer.
CEC_NALCMS_DOMINANCE_THRESHOLD <- 0.55

# Windowed raster endpoints, tried in order. `type` selects the access strategy;
# `crs` is the source CRS EPSG code (used to window-crop before reprojecting to
# 5070). `bulk = TRUE` endpoints are only used when allow_bulk_download = TRUE.
CEC_NALCMS_ENDPOINTS <- list(
  list(
    id   = "nrcan_datacube_cog",
    type = "cog",
    url  = paste0("/vsicurl/https://datacube-prod-data-public.s3.ca-central-1.",
                  "amazonaws.com/store/land/landcover/",
                  "landcover-2020-classification.tif"),
    crs  = 3979L,
    bulk = FALSE,
    note = "NRCan datacube COG (Canada + northern US border)"
  ),
  list(
    id   = "cec_usa_deflate_zip",
    type = "vsizip",
    url  = paste0("/vsizip//vsicurl/https://www.cec.org/files/atlas_layers/",
                  "1_terrestrial_ecosystems/1_01_0_land_cover_2020_30m/",
                  "usa_land_cover_2020v2_30m_tif.zip/usa_land_cover_2020v2_30m_tif/",
                  "USA_NALCMS_landcover_2020v2_30m/data/",
                  "USA_NALCMS_landcover_2020v2_30m.tif"),
    crs  = NA_integer_,
    bulk = TRUE,
    note = "CEC CONUS GeoTIFF inside DEFLATE zip (slow full-stream; opt-in)"
  )
)

# Filename of the local CONUS COG produced by the one-time bulk download +
# COG conversion (see data/cec/). Kept native-CRS (WGS84 Lambert Azimuthal
# Equal-Area) and internally 512-tiled with NEAREST overviews, so a windowed
# crop touches only the AOI's tiles — no network, no full-file stream.
CEC_LOCAL_COG_FILENAME <- "USA_NALCMS_landcover_2020v2_30m_cog.tif"

#' Resolve the local CEC CONUS COG path across run contexts
#'
#' Probed in order: the REWICOV_CEC_COG environment variable (an explicit file
#' path), the "cec" subdirectory of the shared cache volume (where a container
#' deployment keeps the multi-GB COG), and the source checkout's data/cec/
#' relative to the working directory (developer machines).
#'
#' @return Absolute path to the local COG, or NULL if it is not present.
cec_local_cog_path <- function() {
  env_path <- Sys.getenv("REWICOV_CEC_COG", "")
  cands <- c(if (nzchar(env_path)) env_path,
             file.path(rewicov_cache_root(), "cec", CEC_LOCAL_COG_FILENAME),
             file.path("data", "cec", CEC_LOCAL_COG_FILENAME),
             file.path("..", "data", "cec", CEC_LOCAL_COG_FILENAME))
  hit <- cands[file.exists(cands)]
  if (length(hit) > 0) normalizePath(hit[1], mustWork = FALSE) else NULL
}

#' Per-class hectare areas for a categorical raster crop
#'
#' Counts cells of each NALCMS class 1..19 in a (already crop+masked) SpatRaster
#' and converts counts to hectares using the raster's own cell size. Classes
#' absent from the crop are returned as 0.
#'
#' @param r SpatRaster (categorical, EPSG:5070). May be NULL.
#' @param cell_ha Numeric hectares per cell. If NULL, derived from res(r).
#' @return Named numeric vector length 19 (V1..V19), hectares.
cec_class_areas_ha <- function(r, cell_ha = NULL) {
  areas <- stats::setNames(rep(0, length(CEC_NALCMS_V_COLS)), CEC_NALCMS_V_COLS)
  if (is.null(r)) return(areas)

  if (is.null(cell_ha)) {
    rs <- tryCatch(terra::res(r), error = function(e) c(NA_real_, NA_real_))
    cell_ha <- if (any(is.na(rs))) NA_real_ else prod(rs) / 1e4
  }
  if (is.na(cell_ha) || cell_ha <= 0) return(areas)

  fr <- tryCatch(terra::freq(r, bylayer = FALSE), error = function(e) NULL)
  if (is.null(fr) || nrow(fr) == 0) return(areas)

  vals <- suppressWarnings(as.integer(as.character(fr$value)))
  for (i in seq_len(nrow(fr))) {
    v <- vals[i]
    if (!is.na(v) && v >= 1 && v <= 19) {
      areas[[paste0("V", v)]] <- areas[[paste0("V", v)]] + fr$count[i] * cell_ha
    }
  }
  areas
}

#' Compute the named aggregate areas from a V1..V19 hectare vector
#' @param a Named numeric vector (V1..V19) of hectares
#' @return Named numeric vector of the aggregate columns (hectares)
cec_aggregate_areas <- function(a) {
  vapply(CEC_NALCMS_AGGREGATES,
         function(codes) sum(a[paste0("V", codes)], na.rm = TRUE),
         numeric(1))
}

#' Fetch (or window-read) the CEC NALCMS 2020 land-cover raster for an AOI
#'
#' Opens a windowed COG via GDAL `/vsicurl/` (see CEC_NALCMS_ENDPOINTS) and crops
#' to the AOI bounding box so only the AOI's byte-ranges are downloaded. The
#' cropped snippet is reprojected (nearest neighbour, class-preserving) onto the
#' canonical EPSG:5070 30 m grid and cached like fetch_raster_snippet(). Never
#' throws; on any failure returns list(raster = NULL, error = <chr>).
#'
#' @param aoi sf object — the largest buffer extent.
#' @param resolution Numeric target cell size in metres (default 30, native).
#' @param allow_bulk_download Logical; if TRUE also try `bulk` endpoints (the
#'   slow CEC DEFLATE-zip CONUS read). Default FALSE.
#' @return list(raster = SpatRaster | NULL, error = character | NULL)
#' @export
fetch_cec_landcover <- function(aoi, resolution = 30, allow_bulk_download = FALSE) {
  # --- AOI bbox in the canonical working CRS (EPSG:5070) --------------------
  aoi_5070 <- tryCatch(sf::st_transform(aoi, sf::st_crs(5070)),
                       error = function(e) NULL)
  if (is.null(aoi_5070)) {
    return(list(raster = NULL, error = "CEC NALCMS: AOI reprojection to EPSG:5070 failed"))
  }
  bbox_5070 <- sf::st_bbox(aoi_5070)
  if (any(is.na(bbox_5070)) || any(is.infinite(as.numeric(bbox_5070)))) {
    return(list(raster = NULL, error = "CEC NALCMS: invalid AOI bounding box"))
  }

  # --- cache check ----------------------------------------------------------
  cpath  <- cache_path_for("cec_landcover", bbox_5070, resolution)
  cached <- read_cached_raster(cpath)
  if (!is.null(cached)) return(list(raster = cached, error = NULL))

  # --- GDAL /vsicurl tuning (save & restore) --------------------------------
  gdal_cfg <- c(
    VSI_CACHE                          = "TRUE",
    GDAL_HTTP_MULTIRANGE               = "YES",
    GDAL_HTTP_MERGE_CONSECUTIVE_RANGES = "YES",
    GDAL_HTTP_MAX_RETRY                = "3",
    GDAL_HTTP_RETRY_DELAY              = "2"
  )
  old_cfg <- Sys.getenv(names(gdal_cfg), unset = NA_character_, names = TRUE)
  tryCatch(do.call(Sys.setenv, as.list(gdal_cfg)), error = function(e) NULL)
  on.exit({
    tryCatch({
      to_unset <- names(old_cfg)[is.na(old_cfg)]
      if (length(to_unset) > 0) Sys.unsetenv(to_unset)
      keep <- old_cfg[!is.na(old_cfg)]
      if (length(keep) > 0) do.call(Sys.setenv, as.list(keep))
    }, error = function(e) NULL)
  }, add = TRUE)

  endpoints <- Filter(function(ep) allow_bulk_download || !isTRUE(ep$bulk),
                      CEC_NALCMS_ENDPOINTS)

  # Prefer the local CONUS COG when present: no network, and a windowed crop
  # reads only the AOI's internal tiles. crs = NA so the source CRS is read
  # straight from the file (native LAEA has no EPSG code).
  local_cog <- cec_local_cog_path()
  if (!is.null(local_cog)) {
    endpoints <- c(list(list(id = "local_conus_cog", type = "cog",
                             url = local_cog, crs = NA_integer_, bulk = FALSE,
                             note = "Local CEC CONUS COG (data/cec/)")),
                   endpoints)
    log_msg("  CEC NALCMS: local CONUS COG found — using it first (offline).")
  }

  errors <- character(0)
  raster_obj <- NULL

  for (ep in endpoints) {
    log_msg("  CEC NALCMS: trying source '", ep$id, "' (", ep$note, ") ...")
    r_win <- tryCatch({
      r <- retry_with_backoff(function() terra::rast(ep$url),
                              max_attempts = 2, label = paste0("CEC ", ep$id, " open"))

      # Window-crop in the SOURCE CRS so only the AOI byte-ranges are fetched.
      src_crs <- if (!is.na(ep$crs)) sf::st_crs(ep$crs) else sf::st_crs(terra::crs(r))
      aoi_src <- sf::st_transform(aoi, src_crs)
      win_ext <- terra::ext(terra::vect(aoi_src))
      rc <- retry_with_backoff(function() terra::crop(r, win_ext),
                               max_attempts = 2, label = paste0("CEC ", ep$id, " crop"))
      rc
    }, error = function(e) {
      # terra reports "extents do not overlap" when the AOI is outside the
      # source's coverage — treat as a (non-fatal) miss for this endpoint.
      log_msg("    '", ep$id, "' unavailable / no coverage: ", e$message)
      errors <<- c(errors, paste0(ep$id, ": ", e$message))
      NULL
    })

    if (is.null(r_win)) next

    # Reject an all-empty / all-NoData window (e.g. AOI just outside coverage).
    has_data <- tryCatch({
      mm <- terra::minmax(r_win)
      !all(is.na(mm)) && is.finite(mm[2, 1]) && mm[2, 1] >= 1
    }, error = function(e) FALSE)
    if (!isTRUE(has_data)) {
      log_msg("    '", ep$id, "' returned no land-cover data over the AOI — skipping.")
      errors <- c(errors, paste0(ep$id, ": no data over AOI"))
      next
    }

    # Reproject the small window onto EPSG:5070 (nearest = class-preserving).
    cur_code <- tryCatch(terra::crs(r_win, describe = TRUE)$code,
                         error = function(e) NA_character_)
    if (is.na(cur_code) || cur_code != "5070") {
      r_win <- tryCatch(
        terra::project(r_win, "EPSG:5070", method = "near"),
        error = function(e) {
          log_msg("    WARNING: reprojection to EPSG:5070 failed (", e$message,
                  "); keeping source CRS.")
          r_win
        })
    }
    names(r_win) <- "cec_landcover"
    raster_obj <- r_win
    log_msg("  CEC NALCMS: source '", ep$id, "' OK — ", ncol(raster_obj), "x",
            nrow(raster_obj), " px @ ", paste(round(terra::res(raster_obj)), collapse = "x"), " m")
    break
  }

  if (is.null(raster_obj)) {
    msg <- paste0("CEC NALCMS: no source covered the AOI",
                  if (length(errors)) paste0(" [", paste(errors, collapse = "; "), "]") else "")
    log_msg("  ", msg)
    return(list(raster = NULL, error = msg))
  }

  # --- write to cache on success (non-fatal) --------------------------------
  tryCatch({
    terra::writeRaster(raster_obj, cpath, overwrite = TRUE)
    log_msg("  CEC NALCMS cached to ", basename(cpath))
  }, error = function(e) log_msg("  CEC NALCMS cache write failed (non-fatal): ", e$message))

  list(raster = raster_obj, error = NULL)
}

#' Extract per-buffer CEC NALCMS class areas (LONG data.frame)
#'
#' For each buffer scale and feature, crops + masks the CEC land-cover raster to
#' the buffer polygon and computes the area (hectares) of every NALCMS class
#' (V1..V19) plus the named aggregates. Mirrors the crop+mask strategy of
#' extract_landscape_metrics(). Emits BASE column names only (no buffer suffix);
#' the supervisor pivot appends `_<buffer>`.
#'
#' @param buffers Named list of sf objects (one per buffer scale).
#' @param raster_obj SpatRaster (categorical, EPSG:5070) or NULL.
#' @return LONG data.frame: uid, buffer_scale, V1..V19, conifer, deciduous,
#'   mixf, forest, shrub, grass, barren, crop, agricgrass (all hectares). NULL if
#'   raster_obj is NULL.
#' @export
extract_cec_covariates <- function(buffers, raster_obj) {
  if (is.null(raster_obj)) {
    log_msg("CEC NALCMS: no raster — skipping per-buffer extraction.")
    return(NULL)
  }
  if (is.null(buffers) || length(buffers) == 0) return(NULL)

  log_msg("Extracting CEC NALCMS class areas across ", length(buffers),
          " buffer scale(s) ...")

  r_crs   <- terra::crs(raster_obj)
  cell_ha <- prod(terra::res(raster_obj)) / 1e4
  agg_names <- names(CEC_NALCMS_AGGREGATES)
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

      v_areas <- cec_class_areas_ha(r_crop, cell_ha)
      agg     <- cec_aggregate_areas(v_areas)

      row <- data.frame(uid = uid, buffer_scale = as.numeric(scale),
                        stringsAsFactors = FALSE)
      for (nm in CEC_NALCMS_V_COLS) row[[nm]] <- unname(v_areas[[nm]])
      for (nm in agg_names)         row[[nm]] <- unname(agg[[nm]])
      scale_rows[[fi]] <- row
    }

    results_list[[scale]] <- dplyr::bind_rows(scale_rows)
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- dplyr::bind_rows(results_list)
  log_msg("CEC NALCMS extraction complete — ", nrow(out), " rows, ",
          length(CEC_NALCMS_V_COLS) + length(agg_names), " metric columns.")
  out
}

#' Determine the dominant aggregated land-cover class within the 12 km buffer
#'
#' Using the 12 km (12000 m) buffer, computes the area of each dominance class
#' {forest, agricgrass, shrub, barren, urban} as a fraction of the total
#' classified buffer area. If the largest exceeds 55 %, `landcover` is that
#' class name; otherwise `"mixed"`. Features with no classified data get NA.
#'
#' @param buffers Named list of sf objects (must include the "12000" scale).
#' @param raster_obj SpatRaster (categorical, EPSG:5070) or NULL.
#' @return data.frame(uid, landcover) — one row per feature. NULL if raster_obj
#'   is NULL. `landcover` is character (a class name or "mixed", NA if no data).
#' @export
extract_cec_dominant <- function(buffers, raster_obj) {
  if (is.null(raster_obj)) {
    log_msg("CEC NALCMS: no raster — skipping dominant-class extraction.")
    return(NULL)
  }
  if (is.null(buffers) || length(buffers) == 0) return(NULL)

  # Locate the 12 km buffer (fall back to the largest scale if absent).
  scale_key <- if ("12000" %in% names(buffers)) "12000" else {
    nums <- suppressWarnings(as.numeric(names(buffers)))
    names(buffers)[which.max(nums)]
  }
  buf <- buffers[[scale_key]]
  log_msg("Extracting CEC NALCMS dominant class within the ", scale_key,
          " m buffer ...")

  r_crs    <- terra::crs(raster_obj)
  buf_proj <- sf::st_transform(buf, sf::st_crs(r_crs))
  cell_ha  <- prod(terra::res(raster_obj)) / 1e4
  dom_names <- names(CEC_NALCMS_DOMINANCE)

  rows <- vector("list", nrow(buf_proj))
  for (fi in seq_len(nrow(buf_proj))) {
    feat <- buf_proj[fi, ]
    uid  <- feat$uid

    feat_vect <- terra::vect(feat)
    r_crop <- tryCatch({
      rc <- terra::crop(raster_obj, feat_vect)
      terra::mask(rc, feat_vect)
    }, error = function(e) NULL)

    v_areas   <- cec_class_areas_ha(r_crop, cell_ha)
    total_ha  <- sum(v_areas, na.rm = TRUE)

    label <- NA_character_
    if (total_ha > 0) {
      dom_ha <- vapply(CEC_NALCMS_DOMINANCE,
                       function(codes) sum(v_areas[paste0("V", codes)], na.rm = TRUE),
                       numeric(1))
      shares <- dom_ha / total_ha
      top    <- which.max(shares)
      label  <- if (shares[top] > CEC_NALCMS_DOMINANCE_THRESHOLD) dom_names[top] else "mixed"
    }
    rows[[fi]] <- data.frame(uid = uid, landcover = label, stringsAsFactors = FALSE)
  }

  out <- dplyr::bind_rows(rows)
  log_msg("CEC NALCMS dominant-class extraction complete — ", nrow(out), " feature(s).")
  out
}
