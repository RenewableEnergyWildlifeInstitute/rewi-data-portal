# The landscape ("Z") for a user's site.
#
# rewicov::site_covariates() downloads NLCD, 3DEP, NHD and CHELSA windows and
# can take minutes for a new site. A Shiny app is one R process serving every
# session, so running it inline would freeze the app for everyone. Instead a
# cache hit is answered immediately and a miss runs in a background R process
# (callr), which the session polls. Results land in the shared /cache volume
# (rewicov's per-site RDS cache), never in the warehouse: wh_app is read-only.

LANDSCAPE_SCALES <- c(400, 1600, 3000, 12000)

#' Build the site geometry from the map: a clicked point or a drawn polygon
#'
#' @param feature GeoJSON feature (list) from leaflet.extras' draw events, or
#'   NULL
#' @param click list(lng, lat) from a map click, or NULL
#' @return sf (EPSG:4326) with uid "site", or NULL
site_from_map <- function(feature = NULL, click = NULL) {
  if (!is.null(feature) && !is.null(feature$geometry)) {
    json <- jsonlite::toJSON(feature$geometry, auto_unbox = TRUE, digits = NA)
    g <- tryCatch(sf::st_read(as.character(json), quiet = TRUE),
                  error = function(e) NULL)
    if (!is.null(g) && nrow(g) == 1) {
      sf::st_crs(g) <- sf::st_crs(4326)
      return(sf::st_sf(uid = "site", geometry = sf::st_geometry(g)))
    }
  }
  if (!is.null(click) && is.numeric(click$lng) && is.numeric(click$lat)) {
    pt <- sf::st_sfc(sf::st_point(c(click$lng, click$lat)), crs = 4326)
    return(sf::st_sf(uid = "site", geometry = pt))
  }
  NULL
}

#' Footprint area in hectares for a drawn polygon, NA for a point
site_polygon_area_ha <- function(site) {
  if (is.null(site)) return(NA_real_)
  type <- as.character(sf::st_geometry_type(site))[1]
  if (!type %in% c("POLYGON", "MULTIPOLYGON")) return(NA_real_)
  as.numeric(sf::st_area(sf::st_transform(site, 5070)))[1] / 1e4
}

#' The cached landscape row for a site, or NULL on a cache miss
landscape_from_cache <- function(site, footprint_ha, nlcd_year,
                                 cache_dir = rewicov::rewicov_cache_dir("site_covariates")) {
  hash <- rewicov::site_geometry_hash(site, footprint_ha, LANDSCAPE_SCALES,
                                      nlcd_year)
  path <- file.path(cache_dir, paste0(hash, ".rds"))
  if (!file.exists(path)) return(NULL)
  row <- tryCatch(readRDS(path), error = function(e) NULL)
  if (!is.data.frame(row) || nrow(row) != 1) return(NULL)
  row
}

#' Start computing a landscape in a background R process
#'
#' @return a callr::r_bg process; its result is the one-row data.frame
landscape_job_start <- function(site, footprint_ha, nlcd_year,
                                cache_dir = rewicov::rewicov_cache_dir("site_covariates")) {
  log_file <- tempfile("landscape-", fileext = ".log")
  callr::r_bg(
    function(site, footprint_ha, scales, nlcd_year, cache_dir) {
      suppressPackageStartupMessages(library(rewicov))
      rewicov::site_covariates_cached(site, footprint_ha = footprint_ha,
                                      scales = scales, nlcd_year = nlcd_year,
                                      cache_dir = cache_dir)
    },
    args = list(site = site, footprint_ha = footprint_ha,
                scales = LANDSCAPE_SCALES, nlcd_year = nlcd_year,
                cache_dir = cache_dir),
    stdout = log_file, stderr = "2>&1", supervise = TRUE,
    package = FALSE)
}

#' Last progress line written by a landscape job (rewicov::log_msg output)
landscape_job_progress <- function(job) {
  path <- tryCatch(job$get_output_file(), error = function(e) NULL)
  if (is.null(path) || !file.exists(path)) return("")
  lines <- tryCatch(readLines(path, warn = FALSE), error = function(e) character(0))
  lines <- lines[nzchar(trimws(lines))]
  if (length(lines) == 0) "" else utils::tail(lines, 1)
}
