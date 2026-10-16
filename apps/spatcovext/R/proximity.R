# ---------------------------------------------------------------------------
# Proximity flags predictor module
# ---------------------------------------------------------------------------
# Per-feature (SCALAR) covariates — one value per input feature, NOT buffered:
#   coastal     — facility within 20 km of the North American coastline
#   Glakes20km  — facility within 20 km of the Great Lakes
#
# Both are character flags: "yes" / "no" (or NA if the reference layer is
# unavailable). Emits BASE column names only (no buffer suffix); the supervisor
# joins the result onto the per-feature table on `uid`.
#
# Part of the rewicov package, so it may call log_msg(), get_country_boundaries(),
# etc. directly.
# ---------------------------------------------------------------------------

# Distance threshold for both proximity flags (metres).
.PROXIMITY_THRESHOLD_M <- 20000

# The five Great Lakes as named in the Natural Earth lakes layer (`name` field).
.GREAT_LAKES_NAMES <- c("Lake Superior", "Lake Michigan", "Lake Huron",
                        "Lake Erie", "Lake Ontario")

# Generous North American bounding box (WGS84) used to crop the global Natural
# Earth layers before reprojecting to EPSG:5070. Cropping avoids projecting
# antipodal / far-from-NA geometry through CONUS Albers (which can yield NA or
# Inf coordinates) and keeps the distance computation fast.
.NA_CROP_BBOX <- c(xmin = -170, ymin = 14, xmax = -50, ymax = 75)

# Session caches live in .rewicov_state (coastline, great_lakes), like the
# country boundaries, so repeated calls don't re-download / re-project. A
# package namespace is locked, so module-level `<<-` caches no longer work.

#' Crop a global WGS84 sf layer to North America and reproject to EPSG:5070
#'
#' @param layer sf object in (or convertible to) EPSG:4326
#' @return sf object in EPSG:5070, cropped to the NA bounding box
.crop_to_na_5070 <- function(layer) {
  layer_ll <- sf::st_transform(layer, sf::st_crs(4326))
  bbox <- sf::st_bbox(.NA_CROP_BBOX, crs = sf::st_crs(4326))
  cropped <- tryCatch(
    suppressWarnings(sf::st_crop(layer_ll, bbox)),
    error = function(e) {
      log_msg("  Proximity: st_crop to NA bbox failed (", e$message,
              "); using uncropped layer.")
      layer_ll
    })
  if (is.null(cropped) || nrow(cropped) == 0) cropped <- layer_ll
  sf::st_transform(cropped, sf::st_crs(5070))
}

#' Get the North American coastline as lines (lazy-loaded, cached, EPSG:5070)
#'
#' @return sf MULTILINESTRING object in EPSG:5070, or NULL if unavailable
get_na_coastline <- function() {
  if (!is.null(.rewicov_state$coastline)) return(.rewicov_state$coastline)

  coast <- tryCatch({
    log_msg("Proximity: loading Natural Earth coastline (one-time) ...")
    cl <- rnaturalearth::ne_coastline(scale = "medium", returnclass = "sf")
    .crop_to_na_5070(cl)
  }, error = function(e) {
    log_msg("  Proximity: coastline fetch failed (", e$message, ").")
    NULL
  })

  if (!is.null(coast)) {
    log_msg("  Proximity: coastline ready (", nrow(coast), " line features).")
    .rewicov_state$coastline <- coast
  }
  coast
}

#' Get the five Great Lakes as polygons (lazy-loaded, cached, EPSG:5070)
#'
#' Downloads the Natural Earth 1:10m physical lakes layer and filters to the
#' five Great Lakes by name. Falls back to NULL (callers degrade to NA) if the
#' layer cannot be fetched or none of the named lakes are found.
#'
#' @return sf POLYGON object in EPSG:5070, or NULL if unavailable
get_great_lakes <- function() {
  if (!is.null(.rewicov_state$great_lakes)) return(.rewicov_state$great_lakes)

  lakes <- tryCatch({
    log_msg("Proximity: downloading Natural Earth lakes layer (one-time) ...")
    lk <- rnaturalearth::ne_download(scale = 10, type = "lakes",
                                     category = "physical", returnclass = "sf")
    if (is.null(lk) || !("name" %in% names(lk))) {
      log_msg("  Proximity: lakes layer missing 'name' field.")
      return(NULL)
    }
    gl <- lk[!is.na(lk$name) & lk$name %in% .GREAT_LAKES_NAMES, ]
    if (nrow(gl) == 0) {
      log_msg("  Proximity: no Great Lakes matched in lakes layer.")
      return(NULL)
    }
    .crop_to_na_5070(gl)
  }, error = function(e) {
    log_msg("  Proximity: Great Lakes fetch failed (", e$message, ").")
    NULL
  })

  if (!is.null(lakes) && nrow(lakes) > 0) {
    log_msg("  Proximity: Great Lakes ready (", nrow(lakes), " polygon(s): ",
            paste(sort(unique(lakes$name)), collapse = ", "), ").")
    .rewicov_state$great_lakes <- lakes
  } else {
    lakes <- NULL
  }
  lakes
}

#' Reduce features to one representative point each (EPSG:5070)
#'
#' Uses st_point_on_surface (guaranteed to fall inside the polygon), falling
#' back to st_centroid if that fails.
#'
#' @param features sf object (assumed / coerced to EPSG:5070)
#' @return sfc of POINT geometries in EPSG:5070, one per feature
.feature_points_5070 <- function(features) {
  feats <- sf::st_transform(features, sf::st_crs(5070))
  feats <- tryCatch(sf::st_make_valid(feats), error = function(e) feats)
  pts <- tryCatch(
    suppressWarnings(sf::st_point_on_surface(sf::st_geometry(feats))),
    error = function(e) {
      log_msg("  Proximity: st_point_on_surface failed (", e$message,
              "); falling back to st_centroid.")
      suppressWarnings(sf::st_centroid(sf::st_geometry(feats)))
    })
  pts
}

#' Minimum distance (metres) from each point to a target layer
#'
#' @param points sfc of POINTs in EPSG:5070
#' @param target sf/sfc layer in EPSG:5070 (or NULL)
#' @return numeric vector (one per point); all NA if target is NULL/empty
.min_distance_m <- function(points, target) {
  n <- length(points)
  if (is.null(target) || nrow(as.data.frame(target)) == 0) {
    return(rep(NA_real_, n))
  }
  dmat <- tryCatch(
    sf::st_distance(points, sf::st_geometry(target)),
    error = function(e) {
      log_msg("  Proximity: st_distance failed (", e$message, ").")
      NULL
    })
  if (is.null(dmat)) return(rep(NA_real_, n))
  # dmat is an n x m units matrix; take the row-wise minimum in metres.
  as.numeric(apply(matrix(as.numeric(dmat), nrow = n), 1, min))
}

#' Convert a distance vector to "yes"/"no" flags against the threshold
#' @param dist numeric metres (may contain NA)
#' @return character vector of "yes"/"no"/NA
.distance_to_flag <- function(dist) {
  ifelse(is.na(dist), NA_character_,
         ifelse(dist <= .PROXIMITY_THRESHOLD_M, "yes", "no"))
}

#' Extract proximity-flag covariates (per-feature scalars)
#'
#' Computes, for each input feature, whether it lies within 20 km of the North
#' American coastline (`coastal`) and within 20 km of the Great Lakes
#' (`Glakes20km`). Each feature is reduced to a representative point and the
#' distance to each reference layer is computed in EPSG:5070.
#'
#' This is a SCALAR / per-feature contract: exactly one row per `uid`, no
#' `buffer_scale` column, BASE column names only.
#'
#' Degrades gracefully: if a reference layer cannot be fetched, its column is
#' filled with NA and the failure is logged; exceptions never escape.
#'
#' @param features Original sf object (features, EPSG:5070) with a `uid` column
#' @return data.frame(uid, coastal, Glakes20km), one row per uid
#' @export
extract_proximity_covariates <- function(features) {
  na_result <- function(uids) {
    data.frame(uid = uids, coastal = NA_character_,
               Glakes20km = NA_character_, stringsAsFactors = FALSE)
  }

  tryCatch({
    if (is.null(features) || nrow(features) == 0) {
      log_msg("Proximity: no features supplied; returning empty result.")
      return(na_result(character(0)))
    }

    uids <- if ("uid" %in% names(features)) as.character(features$uid) else
      as.character(seq_len(nrow(features)))

    log_msg("Proximity: computing coastal / Glakes20km flags for ",
            length(uids), " feature(s) ...")

    pts <- .feature_points_5070(features)

    coastline   <- get_na_coastline()
    great_lakes <- get_great_lakes()

    coast_dist <- .min_distance_m(pts, coastline)
    lakes_dist <- .min_distance_m(pts, great_lakes)

    out <- data.frame(
      uid        = uids,
      coastal    = .distance_to_flag(coast_dist),
      Glakes20km = .distance_to_flag(lakes_dist),
      stringsAsFactors = FALSE
    )

    log_msg("Proximity: complete — coastal yes=",
            sum(out$coastal == "yes", na.rm = TRUE), "/", nrow(out),
            ", Glakes20km yes=",
            sum(out$Glakes20km == "yes", na.rm = TRUE), "/", nrow(out),
            if (anyNA(out$Glakes20km)) " (Great Lakes layer unavailable — NA)" else "")
    out
  }, error = function(e) {
    log_msg("Proximity: FAILED (", e$message, ") — returning NA flags.")
    uids <- tryCatch(as.character(features$uid), error = function(e2) character(0))
    if (length(uids) == 0 && !is.null(features)) uids <- as.character(seq_len(nrow(features)))
    na_result(uids)
  })
}
