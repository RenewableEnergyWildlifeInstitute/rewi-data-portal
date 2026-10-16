# ---------------------------------------------------------------------------
# Regions predictor module (SCALAR / per-feature)
#
# Emits four region-membership covariates, one value per uploaded feature:
#   bcr   — NABCI Bird Conservation Region (code - name)
#   eco1  — CEC/EPA Ecoregion Level 1  (code - name)
#   eco2  — CEC/EPA Ecoregion Level 2  (code - name)
#   eco3  — CEC/EPA Ecoregion Level 3  (code - name)
#
# These are buffer-independent: each feature is reduced to a single
# representative point (st_point_on_surface) which is intersected against the
# reference region polygons. Output carries NO buffer_scale column.
#
# Reference layers & verified sources (verified via curl, 2026-07-20):
#   * CEC/EPA Ecoregions of North America (Level 1/2/3):
#       L1: https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/cec_na/na_cec_eco_l1.zip  (HTTP 200)
#       L2: https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/cec_na/na_cec_eco_l2.zip  (HTTP 200)
#       L3: https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/cec_na/NA_CEC_Eco_Level3.zip (HTTP 200)
#     The legacy gaftp.epa.gov paths from predictor_definitions.csv now 404;
#     EPA serves the same shapefiles from the S3 host above. The Level-3
#     shapefile nests all three levels (NA_L1CODE/NAME, NA_L2CODE/NAME,
#     NA_L3CODE/NAME) in one file, so a single download resolves eco1/2/3.
#   * NABCI Bird Conservation Regions (terrestrial master):
#       ArcGIS FeatureServer maintained by Birds Canada on behalf of NABCI —
#       https://services1.arcgis.com/d5M16PKlQTMEVyua/arcgis/rest/services/BCR_terrestrial_master/FeatureServer/59
#     Queried live per-AOI (returns bcr_label + bcr_label_name). The only
#     bulk download Birds Canada offers is a session-tokened geodatabase whose
#     URL is not stable, so a bbox query is used instead.
#
# All downloaded reference layers are cached under the "ref" subdirectory of
# rewicov_cache_dir() (REWICOV_CACHE_DIR, default /cache) and reused across
# calls and container restarts (download ONCE).
# Canonical working CRS is EPSG:5070; uploaded features arrive already in 5070.
# ---------------------------------------------------------------------------

# CEC/EPA Ecoregion Level-3 shapefile (nests L1/L2/L3). Primary + fallback URLs.
.eco_l3_urls <- c(
  "https://dmap-prod-oms-edc.s3.us-east-1.amazonaws.com/ORD/Ecoregions/cec_na/NA_CEC_Eco_Level3.zip"
)

# NABCI BCR terrestrial master ArcGIS FeatureServer query endpoint.
.bcr_query_url <- paste0(
  "https://services1.arcgis.com/d5M16PKlQTMEVyua/arcgis/rest/services/",
  "BCR_terrestrial_master/FeatureServer/59/query"
)

#' Reference-layer cache directory (created on demand)
#'
#' All region reference layers are cached here so repeated extraction calls
#' reuse the download instead of hitting the network again.
#'
#' @return character path to the (created) cache directory
region_ref_dir <- function() {
  rewicov_cache_dir("ref")
}

#' Download, cache, and load the CEC/EPA ecoregion reference layer
#'
#' Downloads the Level-3 Ecoregions of North America shapefile once, reprojects
#' it to the canonical working CRS (EPSG:5070), repairs geometry, and caches the
#' result as an .rds for instant reuse. The Level-3 layer carries the Level-1
#' and Level-2 codes/names as attributes, so this single layer serves all three
#' ecoregion outputs.
#'
#' @return list with element `eco` (an sf polygon layer in EPSG:5070 carrying
#'   NA_L1CODE/NAME, NA_L2CODE/NAME, NA_L3CODE/NAME), or `eco = NULL` if the
#'   download/read failed (offline-safe — never throws).
fetch_region_layers <- function() {
  ref_dir  <- region_ref_dir()
  rds_path <- file.path(ref_dir, "eco_cec_l3_5070.rds")

  # Cache HIT — reuse the reprojected layer.
  if (file.exists(rds_path)) {
    eco <- tryCatch(readRDS(rds_path), error = function(e) NULL)
    if (!is.null(eco)) {
      log_msg("  Region ref cache HIT — ", basename(rds_path))
      return(list(eco = eco))
    }
  }

  eco <- tryCatch({
    zip_path <- file.path(ref_dir, "NA_CEC_Eco_Level3.zip")
    if (!file.exists(zip_path) || file.size(zip_path) < 1e6) {
      log_msg("  Downloading CEC/EPA ecoregion (L3) reference shapefile ...")
      ok <- FALSE
      for (u in .eco_l3_urls) {
        got <- tryCatch(
          retry_with_backoff(function() {
            r <- httr::GET(u, httr::write_disk(zip_path, overwrite = TRUE),
                           httr::timeout(300))
            if (httr::status_code(r) != 200)
              stop("HTTP ", httr::status_code(r))
            r
          }, max_attempts = 3, label = "CEC ecoregion download"),
          error = function(e) {
            log_msg("    ecoregion source failed (", e$message, ")")
            NULL
          })
        if (!is.null(got) && file.exists(zip_path) && file.size(zip_path) > 1e6) {
          ok <- TRUE; break
        }
      }
      if (!ok) stop("all ecoregion download URLs failed")
    }

    unzip_dir <- file.path(ref_dir, "eco_cec_l3")
    dir.create(unzip_dir, showWarnings = FALSE, recursive = TRUE)
    utils::unzip(zip_path, exdir = unzip_dir, overwrite = TRUE)
    shp <- list.files(unzip_dir, pattern = "\\.shp$", full.names = TRUE,
                      recursive = TRUE)
    if (length(shp) == 0) stop("no .shp found in ecoregion archive")

    log_msg("  Reading ecoregion shapefile and reprojecting to EPSG:5070 ...")
    layer <- sf::st_read(shp[1], quiet = TRUE)
    layer <- sf::st_zm(layer, drop = TRUE)
    layer <- sf::st_transform(layer, sf::st_crs(5070))
    layer <- sf::st_make_valid(layer)
    saveRDS(layer, rds_path)
    log_msg("  Ecoregion reference ready (", nrow(layer), " polygons), cached.")
    layer
  }, error = function(e) {
    log_msg("  WARNING: could not obtain ecoregion reference layer (",
            e$message, ") — eco1/eco2/eco3 will be NA.")
    NULL
  })

  list(eco = eco)
}

#' Fetch NABCI BCR polygons intersecting a bbox via the ArcGIS FeatureServer
#'
#' Queries the Birds Canada / NABCI BCR terrestrial master FeatureServer for the
#' (few, large) BCR polygons overlapping the supplied lon/lat bounding box, and
#' returns them reprojected to EPSG:5070. Offline-safe (returns NULL on failure).
#'
#' @param bbox_ll numeric bbox in EPSG:4326 (named xmin/ymin/xmax/ymax)
#' @return sf polygon layer in EPSG:5070 with `bcr_label` and `bcr_label_name`,
#'   or NULL on failure / no coverage.
fetch_bcr_layer <- function(bbox_ll) {
  if (any(is.na(bbox_ll)) || any(is.infinite(bbox_ll))) return(NULL)

  # Pad slightly so a single-feature (zero-area) envelope still returns polygons.
  pad <- 0.01
  geom <- paste(bbox_ll["xmin"] - pad, bbox_ll["ymin"] - pad,
                bbox_ll["xmax"] + pad, bbox_ll["ymax"] + pad, sep = ",")

  tryCatch({
    tmp <- tempfile(fileext = ".geojson")
    log_msg("  Querying NABCI BCR FeatureServer ...")
    res <- retry_with_backoff(function() {
      httr::GET(.bcr_query_url,
                query = list(
                  where        = "1=1",
                  geometry     = geom,
                  geometryType = "esriGeometryEnvelope",
                  inSR         = "4326",
                  outSR        = "4326",
                  spatialRel   = "esriSpatialRelIntersects",
                  outFields    = "bcr_label,bcr_label_name",
                  returnGeometry = "true",
                  f            = "geojson"),
                httr::write_disk(tmp, overwrite = TRUE),
                httr::timeout(120))
    }, max_attempts = 3, label = "BCR query")

    if (httr::status_code(res) != 200) {
      log_msg("  BCR query HTTP ", httr::status_code(res), " — bcr will be NA.")
      return(NULL)
    }
    # Detect an ArcGIS JSON error masquerading as HTTP 200.
    head_txt <- tryCatch(readLines(tmp, n = 1, warn = FALSE), error = function(e) "")
    if (length(head_txt) && grepl('"error"', head_txt, fixed = TRUE) &&
        !grepl('"features"', head_txt, fixed = TRUE)) {
      log_msg("  BCR query returned an error response — bcr will be NA.")
      return(NULL)
    }

    bcr <- sf::st_read(tmp, quiet = TRUE)
    if (is.null(bcr) || nrow(bcr) == 0) return(NULL)
    bcr <- sf::st_zm(bcr, drop = TRUE)
    if (is.na(sf::st_crs(bcr))) sf::st_crs(bcr) <- sf::st_crs(4326)
    bcr <- sf::st_transform(bcr, sf::st_crs(5070))
    bcr <- sf::st_make_valid(bcr)
    log_msg("  BCR reference ready (", nrow(bcr), " polygon(s)).")
    bcr
  }, error = function(e) {
    log_msg("  WARNING: BCR fetch failed (", e$message, ") — bcr will be NA.")
    NULL
  })
}

#' Join representative points to a reference layer and pull a labelled value
#'
#' @param pts sf POINT layer (EPSG:5070) carrying `uid`
#' @param layer sf polygon reference layer (EPSG:5070) or NULL
#' @param code_col character attribute holding the region code (or NA)
#' @param name_col character attribute holding the region name
#' @return character vector aligned to `pts$uid`; "code - name", name, or NA
join_region_value <- function(pts, layer, code_col, name_col) {
  n <- nrow(pts)
  if (is.null(layer) || nrow(layer) == 0) return(rep(NA_character_, n))

  have_code <- !is.null(code_col) && code_col %in% names(layer)
  have_name <- !is.null(name_col) && name_col %in% names(layer)
  if (!have_code && !have_name) return(rep(NA_character_, n))

  keep <- c(if (have_code) code_col, if (have_name) name_col)
  sub  <- layer[, keep]

  joined <- tryCatch(
    sf::st_join(pts["uid"], sub, join = sf::st_intersects, left = TRUE),
    error = function(e) {
      log_msg("  WARNING: region join failed (", e$message, ").")
      NULL
    })
  if (is.null(joined)) return(rep(NA_character_, n))

  # A point on a shared polygon edge can match >1 polygon — keep first per uid.
  joined <- joined[!duplicated(joined$uid), ]
  joined <- joined[match(pts$uid, joined$uid), ]

  code <- if (have_code) as.character(joined[[code_col]]) else NA_character_
  name <- if (have_name) as.character(joined[[name_col]]) else NA_character_

  out <- rep(NA_character_, n)
  for (i in seq_len(n)) {
    ci <- if (have_code) code[i] else NA_character_
    ni <- if (have_name) name[i] else NA_character_
    if (!is.na(ci) && !is.na(ni)) out[i] <- paste0(ci, " - ", ni)
    else if (!is.na(ni))          out[i] <- ni
    else if (!is.na(ci))          out[i] <- ci
  }
  out
}

#' Extract region-membership covariates for each uploaded feature (SCALAR)
#'
#' Reduces every feature to a representative interior point and intersects it
#' against the NABCI BCR and CEC/EPA ecoregion (L1/L2/L3) reference layers.
#' Buffer-independent: one row per `uid`, no buffer_scale column. Never throws —
#' any source that is unreachable yields NA for its column(s).
#'
#' @param features sf object (the original uploaded features, EPSG:5070)
#' @return data.frame(uid, bcr, eco1, eco2, eco3), one row per uid
#' @export
extract_region_covariates <- function(features) {
  log_msg("=== Region covariates (scalar, per-feature) ===")

  # Empty / invalid input — return an empty, well-formed frame.
  empty <- function(uids = character(0)) {
    data.frame(uid = uids, bcr = NA_character_, eco1 = NA_character_,
               eco2 = NA_character_, eco3 = NA_character_,
               stringsAsFactors = FALSE)
  }
  if (is.null(features) || nrow(features) == 0) return(empty())

  uids <- as.character(features$uid)

  # Representative interior point per feature (robust for odd/multipart polys).
  pts <- tryCatch({
    p <- suppressWarnings(sf::st_point_on_surface(sf::st_make_valid(features)))
    if (is.na(sf::st_crs(p))) sf::st_crs(p) <- sf::st_crs(5070)
    p <- sf::st_transform(p, sf::st_crs(5070))
    p$uid <- uids
    p
  }, error = function(e) {
    log_msg("  WARNING: could not derive representative points (", e$message, ").")
    NULL
  })
  if (is.null(pts)) return(empty(uids))

  # --- Ecoregions (L1/L2/L3 from the single nested L3 layer) ---
  eco_layer <- tryCatch(fetch_region_layers()$eco, error = function(e) NULL)
  eco1 <- join_region_value(pts, eco_layer, "NA_L1CODE", "NA_L1NAME")
  eco2 <- join_region_value(pts, eco_layer, "NA_L2CODE", "NA_L2NAME")
  eco3 <- join_region_value(pts, eco_layer, "NA_L3CODE", "NA_L3NAME")

  # --- BCR (live FeatureServer query over the points' bbox) ---
  bcr_vals <- tryCatch({
    pts_ll  <- sf::st_transform(pts, sf::st_crs(4326))
    bbox_ll <- sf::st_bbox(pts_ll)
    bcr_layer <- fetch_bcr_layer(bbox_ll)
    join_region_value(pts, bcr_layer, "bcr_label", "bcr_label_name")
  }, error = function(e) {
    log_msg("  WARNING: BCR extraction failed (", e$message, ").")
    rep(NA_character_, length(uids))
  })

  out <- data.frame(uid = uids, bcr = bcr_vals, eco1 = eco1, eco2 = eco2,
                    eco3 = eco3, stringsAsFactors = FALSE)
  n_ok <- sum(!is.na(out$bcr) | !is.na(out$eco1) |
              !is.na(out$eco2) | !is.na(out$eco3))
  log_msg("=== Region covariates complete — ", nrow(out), " feature(s), ",
          n_ok, " with at least one region assigned ===")
  out
}
