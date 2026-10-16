# ---------------------------------------------------------------------------
# Climate predictor module — CHELSA v2.1 monthly climatologies (1981–2010)
# ---------------------------------------------------------------------------
#
# SCALAR / per-feature contract. For each selected month this module produces
# per-feature scalar covariates (the month is baked into the variable name, NOT
# a buffer scale):
#
#   pr_<MM>  precipitation amount        (CHELSA `pr`)
#   t_<MM>   mean daily air temperature  (CHELSA `tas`)
#   w_<MM>   near-surface wind speed     (CHELSA `sfcWind`)
#
# where <MM> is the two-digit month (e.g. pr_01, t_07, w_12).
#
# Source: CHELSA v2.1 1981–2010 monthly *climatologies* (the WorldClim-style
# "normal" period). There is no single calendar year — each layer is the
# long-term monthly mean over 1981–2010. Global ~1 km (30 arc-second) GeoTIFFs
# in WGS84 (EPSG:4326).
#
# UNITS / SCALE-OFFSET: The CHELSA v2.1 GeoTIFFs store uint16 integers together
# with an embedded GDAL scale/offset. terra reads and APPLIES that embedded
# scale/offset automatically, so this module emits PHYSICAL units, not raw
# integers, and it invents no conversions of its own:
#
#   pr  scale 0.1,   offset 0        -> kg m-2 month-1  (i.e. mm/month)
#   t   scale 0.1,   offset -273.15  -> degrees Celsius (tas)
#   w   scale 0.001, offset 0        -> m s-1
#
# (These embedded factors differ from the raw-encoding notes in
# predictor_definitions.csv — pr "/100", t "K/10" — which describe an older raw
# integer encoding. The values returned here are already scaled to the physical
# units above; the caller/UI should NOT re-apply any divisor.)
#
# WINDOWED READS: The global GeoTIFFs are multi-GB. We never download them
# whole. Instead we open each layer through GDAL's `/vsicurl/` driver
# (`terra::rast(paste0("/vsicurl/", url))`) and `terra::crop()` to the AOI
# bounding box, so only the HTTP byte ranges covering the AOI are fetched.
#
# This module is part of the rewicov package (alongside R/extraction-logic.R), so it may call the
# shared helpers log_msg() and retry_with_backoff() directly.
# ---------------------------------------------------------------------------

# Base URL for CHELSA v2.1 1981–2010 monthly climatologies (verified reachable
# with HTTP range support: Accept-Ranges: bytes, Content-Type: image/tiff).
CHELSA_CLIMATE_BASE <-
  "https://os.zhdk.cloud.switch.ch/chelsav2/GLOBAL/climatologies/1981-2010"

#' Specification for the supported climate variables
#'
#' Maps each requested variable code to the CHELSA sub-directory / file token
#' (`chelsa`) and the output column prefix (`prefix`) emitted by this module.
#'
#' @return Named list; each element is list(chelsa = <dir/token>, prefix = <out>)
climate_variable_spec <- function() {
  list(
    pr = list(chelsa = "pr",      prefix = "pr"),  # precipitation
    t  = list(chelsa = "tas",     prefix = "t"),   # mean daily air temperature
    w  = list(chelsa = "sfcWind", prefix = "w")    # near-surface wind speed
  )
}

#' Build the CHELSA v2.1 GeoTIFF URL for a variable/month
#'
#' @param chelsa_var Character CHELSA token (e.g. "pr", "tas", "sfcWind")
#' @param month Integer month (1–12)
#' @return Character full https URL to the climatology GeoTIFF
chelsa_climate_url <- function(chelsa_var, month) {
  mm <- sprintf("%02d", as.integer(month))
  paste0(CHELSA_CLIMATE_BASE, "/", chelsa_var, "/",
         "CHELSA_", chelsa_var, "_", mm, "_1981-2010_V.2.1.tif")
}

#' Open + window-read a single CHELSA layer over an AOI bounding box
#'
#' Opens the global GeoTIFF via `/vsicurl/` and crops it to the padded AOI
#' bounding box, so only the byte ranges covering the AOI are downloaded.
#'
#' @param url Character https URL to a CHELSA GeoTIFF
#' @param bbox_ext A terra SpatExtent (in EPSG:4326) to crop to
#' @param label Character label for logging
#' @return A cropped SpatRaster, or NULL on any failure
read_chelsa_window <- function(url, bbox_ext, label = "CHELSA layer") {
  tryCatch({
    r <- retry_with_backoff(
      function() terra::rast(paste0("/vsicurl/", url)),
      max_attempts = 3, label = paste0(label, " open")
    )
    # crop() issues the HTTP range requests for just the AOI window. Any network
    # failure here (or in the downstream extract, also wrapped) is caught below.
    retry_with_backoff(
      function() terra::crop(r, bbox_ext),
      max_attempts = 3, label = paste0(label, " crop")
    )
  }, error = function(e) {
    log_msg("  ", label, " — windowed read failed: ", e$message)
    NULL
  })
}

#' Extract CHELSA monthly climate covariates for each feature footprint
#'
#' For every requested variable/month, opens the corresponding CHELSA v2.1
#' 1981–2010 climatology via `/vsicurl/`, crops to the AOI, and computes the
#' coverage-weighted mean value within each feature's polygon footprint. The
#' month is part of the output column name; there is no buffer scale and no
#' `buffer_scale` column. Exactly one row per `uid` is returned.
#'
#' Emitted columns (BASE names only), for each requested variable/month:
#'   pr_<MM>, t_<MM>, w_<MM>  (two-digit month; only requested combos produced)
#'
#' Values are in physical units — terra applies the GeoTIFF-embedded CHELSA
#' scale/offset automatically (pr -> mm/month, t -> degrees C, w -> m/s); this
#' module applies no further conversion. Degrades gracefully: if the source is
#' unreachable or a layer fails, the affected column(s) are returned as NA and a
#' message is logged; exceptions never escape.
#'
#' @param features sf object in EPSG:5070 (the original ingested features). Must
#'   contain a `uid` column; if absent, sequential uids are generated.
#' @param months Integer vector of months to extract (1–12). Default 1:12.
#' @param variables Character vector, any of c("pr","t","w"). Default all three.
#' @return data.frame with `uid` and one column per requested variable/month,
#'   one row per feature. Columns ordered variable-major then month.
#' @export
extract_climate_covariates <- function(features,
                                        months = 1:12,
                                        variables = c("pr", "t", "w")) {
  # -- Validate inputs & derive uids (never throw) --------------------------
  spec <- climate_variable_spec()

  months <- suppressWarnings(as.integer(months))
  months <- months[!is.na(months) & months >= 1 & months <= 12]
  months <- sort(unique(months))

  variables <- intersect(as.character(variables), names(spec))

  if (is.null(features) || !inherits(features, "sf") || nrow(features) == 0) {
    log_msg("Climate: no valid input features — returning empty result.")
    return(data.frame(uid = character(0), stringsAsFactors = FALSE))
  }

  uids <- if ("uid" %in% names(features)) as.character(features$uid) else
    as.character(seq_len(nrow(features)))

  # Column names, variable-major then month (pr_01, pr_07, t_01, ...).
  col_names <- character(0)
  col_plan  <- list()  # each: list(col, chelsa, month, prefix)
  for (v in variables) {
    for (m in months) {
      mm  <- sprintf("%02d", m)
      col <- paste0(spec[[v]]$prefix, "_", mm)
      col_names <- c(col_names, col)
      col_plan[[col]] <- list(col = col, chelsa = spec[[v]]$chelsa, month = m)
    }
  }

  # Pre-seed result with NA columns so we always return the full schema.
  out <- data.frame(uid = uids, stringsAsFactors = FALSE)
  for (col in col_names) out[[col]] <- NA_real_

  if (length(col_names) == 0) {
    log_msg("Climate: no valid months/variables requested — returning uids only.")
    return(out)
  }

  log_msg("=== Climate (CHELSA v2.1) extraction: ", length(variables),
          " variable(s) x ", length(months), " month(s) = ",
          length(col_names), " column(s) over ", nrow(features), " feature(s) ===")

  # Improve /vsicurl reliability & silence the benign EPSG:4326 GeoTIFF-key
  # warning that CHELSA files trigger. GDAL reads these as config options from
  # environment variables of the same name; save & restore prior values.
  gdal_cfg <- c(
    GTIFF_SRS_SOURCE               = "EPSG",
    GDAL_HTTP_MAX_RETRY            = "3",
    GDAL_HTTP_RETRY_DELAY          = "2",
    VSI_CACHE                      = "TRUE",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS = ".tif"
  )
  old_cfg <- Sys.getenv(names(gdal_cfg), unset = NA_character_, names = TRUE)
  tryCatch(do.call(Sys.setenv, as.list(gdal_cfg)), error = function(e) NULL)

  # -- Reproject features to WGS84 (CHELSA CRS) and build the AOI window ------
  feats_ll <- tryCatch({
    g <- sf::st_transform(features, sf::st_crs(4326))
    # Coverage-weighted extraction intersects each polygon with the grid via
    # GEOS, which throws on invalid geometries (self-intersections etc.).
    # Repair here — the module receives the ORIGINAL features, which per the
    # ingest contract are not auto-validated.
    sf::st_make_valid(g)
  }, error = function(e) {
    log_msg("  Climate: reprojection/repair of features to EPSG:4326 failed: ",
            e$message)
    NULL
  })

  if (is.null(feats_ll)) {
    log_msg("Climate: cannot proceed without WGS84 features — all columns NA.")
    return(out)
  }

  bb <- sf::st_bbox(feats_ll)
  if (any(is.na(bb)) || any(is.infinite(as.numeric(bb)))) {
    log_msg("Climate: invalid AOI bounding box — all columns NA.")
    return(out)
  }

  # Pad by ~2 CHELSA cells (~0.017 deg) so footprints near a cell edge are
  # fully covered by the cropped window.
  pad <- 0.05
  bbox_ext <- terra::ext(bb[["xmin"]] - pad, bb[["xmax"]] + pad,
                         bb[["ymin"]] - pad, bb[["ymax"]] + pad)

  feats_vect <- tryCatch(terra::vect(feats_ll), error = function(e) {
    log_msg("  Climate: could not convert features to SpatVector: ", e$message)
    NULL
  })
  if (is.null(feats_vect)) return(out)

  # -- Per (variable, month): windowed read + zonal footprint mean -----------
  t_start <- Sys.time()
  for (col in col_names) {
    plan <- col_plan[[col]]
    url  <- chelsa_climate_url(plan$chelsa, plan$month)
    log_msg("  [", col, "] ", plan$chelsa, " month ", plan$month, " ...")

    rc <- read_chelsa_window(url, bbox_ext, label = col)
    if (is.null(rc)) {
      log_msg("  [", col, "] unavailable — column left NA.")
      next
    }

    vals <- tryCatch({
      # Coverage-weighted (exact) footprint mean guarantees a value for any
      # polygon overlapping the ~1 km grid, even ones smaller than a cell.
      ex <- terra::extract(rc, feats_vect, fun = mean, na.rm = TRUE,
                           exact = TRUE, ID = FALSE)
      as.numeric(ex[[1]])
    }, error = function(e) {
      # exact=TRUE does a GEOS polygon/grid intersection that can still fail on
      # awkward geometries; fall back to the plain cell-centre mean.
      log_msg("  [", col, "] exact extraction failed (", e$message,
              ") — retrying with cell-centre mean ...")
      tryCatch({
        ex <- terra::extract(rc, feats_vect, fun = mean, na.rm = TRUE,
                             ID = FALSE)
        as.numeric(ex[[1]])
      }, error = function(e2) {
        log_msg("  [", col, "] extraction failed: ", e2$message)
        NULL
      })
    })

    if (!is.null(vals) && length(vals) == nrow(out)) {
      vals[is.nan(vals)] <- NA_real_
      out[[col]] <- vals
      n_ok <- sum(!is.na(vals))
      log_msg("  [", col, "] done — ", n_ok, "/", nrow(out),
              " feature(s) with a value.")
    } else {
      log_msg("  [", col, "] value count mismatch — column left NA.")
    }
  }

  # Restore prior GDAL config (best effort): unset those that were unset, and
  # restore any that had a prior value.
  tryCatch({
    to_unset <- names(old_cfg)[is.na(old_cfg)]
    if (length(to_unset) > 0) Sys.unsetenv(to_unset)
    to_restore <- old_cfg[!is.na(old_cfg)]
    if (length(to_restore) > 0) do.call(Sys.setenv, as.list(to_restore))
  }, error = function(e) NULL)

  elapsed <- round(as.numeric(difftime(Sys.time(), t_start, units = "secs")), 1)
  log_msg("=== Climate extraction complete — ", nrow(out), " row(s), ",
          length(col_names), " column(s) in ", elapsed, "s ===")

  out
}
