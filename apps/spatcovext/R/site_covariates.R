# ---------------------------------------------------------------------------
# site_covariates(): one wide row of landscape covariates per site
# ---------------------------------------------------------------------------
#
# The R25 simulation (architecture.md 10.6) needs the same landscape
# description ("Z") at training time (r-batch, for every training facility or
# deployment) and at prediction time (the Shiny app, for the site a user
# clicks or draws). Both call this one function so the model never sees
# features computed two different ways.
#
# It composes the existing extractors rather than adding new data sources:
#
#   per buffer   NLCD class + aggregate areas  extract_nlcd_area_covariates()
#                NHD lake/pond/wetland/streams  extract_hydro_area_covariates()
#   per site     dominant NLCD class            extract_nlcd_dominant()
#                large rivers within 12 km      extract_river12()
#                elevation, ruggedness, area    extract_dem_covariates()
#                BCR and ecoregions L1-L3       extract_region_covariates()
#                coast / Great Lakes flags      extract_proximity_covariates()
#                CHELSA monthly climate         extract_climate_covariates()
#
# Land cover is NLCD, not CEC NALCMS: the CEC windowed endpoint only covers
# about 41.7 N and north, so it would leave most of the US blank.
#
# Columns are named as in data/example/predictor_definitions.csv
# (see site_covariate_name()). Sites are grouped with compute_aoi_clusters() so
# far-apart sites are fetched over their own small windows, never one huge
# bounding box.

# Bump when the columns or their meaning change, so cached rows computed by an
# older definition are not reused (it is part of site_geometry_hash()).
SITE_COVARIATES_VERSION <- "1"

# Hydrography metrics use the CSV's compact suffixes: lake400, lake1600, lake3,
# lake12 (kilometres when the scale is a whole number of km, else metres).
.HYDRO_METRICS <- c("lake", "pond", "wetland", "streams", "stillw", "water")

# Land-cover aggregates the CSV defines only at 12 km, as urban_12 / water_12.
.LANDCOVER_12KM_ONLY <- c("urban", "water")

#' Landscape covariates for sites, one wide row per site
#'
#' Points are first buffered to a circle of `footprint_ha` hectares (the
#' facility footprint), so a clicked location and a drawn polygon of the same
#' area give the same answer. Polygons are used as drawn. Then the footprint is
#' buffered at each of `scales` metres and the covariates are extracted.
#'
#' Every source degrades to NA independently: an unreachable service never
#' fails the whole row.
#'
#' @param geom_sf sf or sfc of sites (any CRS; a missing CRS is taken as
#'   EPSG:4326, as in [ingest_features()]). A `uid` column, if present, is
#'   kept as the row identifier; otherwise rows are named `site_1`, `site_2`...
#' @param footprint_ha numeric facility footprint in hectares, length 1 or one
#'   per row; applied to POINT rows only. NULL (or NA) buffers points by 1 m,
#'   the same convention [ingest_features()] uses for non-polygon uploads.
#' @param scales numeric buffer distances in metres around the footprint.
#' @param nlcd_year integer NLCD release year (see `NLCD_AVAILABLE_YEARS`).
#' @return data.frame with `uid` first and one row per site. Column names follow
#'   predictor_definitions.csv: `facearea_ha`, `elevation`, `ruggedIndx`,
#'   `coastal`, `Glakes20km`, `bcr`, `eco1`-`eco3`, `landcover`, `River12_ha`,
#'   climate `pr_MM`/`t_MM`/`w_MM`, per-buffer land cover `<aggregate>_<m>` and
#'   `nlcd_<code>_<m>` (hectares; `urban_12`/`water_12` at 12 km), and
#'   per-buffer hydrography `lake400`, `lake3`, `streams400`, ... Attribute
#'   `"nlcd_year"` records the land-cover year used.
#' @export
site_covariates <- function(geom_sf, footprint_ha = NULL,
                            scales = c(400, 1600, 3000, 12000),
                            nlcd_year = 2021L) {
  sites <- .as_site_sf(geom_sf)
  scales <- sort(unique(as.numeric(scales)))
  if (length(scales) == 0 || any(is.na(scales)) || any(scales <= 0)) {
    stop("site_covariates: scales must be positive distances in metres")
  }
  nlcd_year <- as.integer(nlcd_year)
  if (!nlcd_year %in% NLCD_AVAILABLE_YEARS) {
    stop("site_covariates: nlcd_year must be one of ",
         paste(NLCD_AVAILABLE_YEARS, collapse = ", "))
  }

  log_msg("=== site_covariates: ", nrow(sites), " site(s), scales ",
          paste(scales, collapse = "/"), " m, NLCD ", nlcd_year, " ===")

  footprints <- site_footprints(sites, footprint_ha)
  buffers <- generate_buffers(footprints, scales)
  clusters <- compute_aoi_clusters(buffers[[as.character(max(scales))]])

  per_buffer_lc <- list()
  per_buffer_hydro <- list()
  scalars <- list()

  for (k in seq_len(clusters$n_clusters)) {
    uids <- clusters$assignments$uid[clusters$assignments$cluster == k]
    log_msg("--- site cluster ", k, "/", clusters$n_clusters, ": ",
            length(uids), " site(s) ---")
    part <- .site_cluster_covariates(
      footprints[footprints$uid %in% uids, ],
      subset_buffers(buffers, uids),
      nlcd_year = nlcd_year)
    per_buffer_lc[[k]] <- part$landcover
    per_buffer_hydro[[k]] <- part$hydro
    scalars[[k]] <- part$scalars
  }

  # Region and proximity layers are national/continental and cached once, so
  # they run over all sites together.
  site_scalars <- list(
    .bind_or_null(scalars),
    .safe_frame(extract_region_covariates(footprints), "regions"),
    .safe_frame(extract_proximity_covariates(footprints), "proximity"))

  out <- .assemble_site_row(
    uids = footprints$uid,
    landcover_long = .bind_or_null(per_buffer_lc),
    hydro_long = .bind_or_null(per_buffer_hydro),
    scalars = site_scalars)
  attr(out, "nlcd_year") <- nlcd_year
  log_msg("=== site_covariates complete: ", nrow(out), " row(s), ",
          ncol(out) - 1L, " covariate column(s) ===")
  out
}

#' Coerce input to an sf of sites with a unique `uid` column
#' @noRd
.as_site_sf <- function(geom_sf) {
  if (inherits(geom_sf, "sfc")) geom_sf <- sf::st_sf(geometry = geom_sf)
  if (!inherits(geom_sf, "sf")) {
    stop("site_covariates: geom_sf must be an sf or sfc object")
  }
  if (nrow(geom_sf) == 0) stop("site_covariates: geom_sf has no rows")
  geom_sf <- sf::st_zm(geom_sf, drop = TRUE)
  if (is.na(sf::st_crs(geom_sf))) sf::st_crs(geom_sf) <- sf::st_crs(4326)
  if (any(sf::st_is_empty(geom_sf))) stop("site_covariates: empty geometry")
  uid <- if ("uid" %in% names(geom_sf)) as.character(geom_sf$uid) else
    paste0("site_", seq_len(nrow(geom_sf)))
  if (anyNA(uid) || anyDuplicated(uid)) {
    stop("site_covariates: uid values must be unique and not NA")
  }
  sf::st_sf(uid = uid, geometry = sf::st_geometry(geom_sf))
}

#' Facility footprints in EPSG:5070
#'
#' POINT rows become circles of `footprint_ha` hectares (radius
#' sqrt(area / pi)); polygons are kept; any other geometry, and points without
#' a footprint area, get the 1 m buffer that ingest_features() applies to
#' non-polygon uploads.
#'
#' @param sites sf with a `uid` column
#' @param footprint_ha numeric length 1 or nrow(sites), or NULL
#' @return sf (EPSG:5070) of MULTIPOLYGON footprints with `uid`
#' @export
site_footprints <- function(sites, footprint_ha = NULL) {
  sites <- .as_site_sf(sites)
  n <- nrow(sites)
  fp <- if (is.null(footprint_ha)) rep(NA_real_, n) else as.numeric(footprint_ha)
  if (length(fp) == 1L) fp <- rep(fp, n)
  if (length(fp) != n) {
    stop("site_footprints: footprint_ha must have length 1 or one per site")
  }
  if (any(!is.na(fp) & fp <= 0)) stop("site_footprints: footprint_ha must be > 0")

  proj <- sf::st_transform(sites, sf::st_crs(5070))
  types <- as.character(sf::st_geometry_type(proj))
  is_poly <- types %in% c("POLYGON", "MULTIPOLYGON")
  radius <- ifelse(types == "POINT" & !is.na(fp), sqrt(fp * 1e4 / pi), 1)

  geoms <- lapply(seq_len(n), function(i) {
    g <- sf::st_geometry(proj)[i]
    if (is_poly[i]) g else sf::st_buffer(g, dist = radius[i])
  })
  geom <- do.call(c, geoms)
  out <- sf::st_sf(uid = proj$uid, geometry = sf::st_make_valid(geom))
  out <- sf::st_cast(out, "MULTIPOLYGON")
  out
}

#' Every cluster-scoped extractor for one AOI cluster
#'
#' Rasters and hydrography are fetched over this cluster's largest buffer only.
#' @noRd
.site_cluster_covariates <- function(features, buffers, nlcd_year) {
  largest <- buffers[[length(buffers)]]
  aoi <- sf::st_sf(geometry = sf::st_union(sf::st_geometry(largest)))

  lc <- tryCatch(
    fetch_raster_snippet(aoi, "landcover", resolution = 30, nlcd_year = nlcd_year),
    error = function(e) list(raster = NULL, error = conditionMessage(e)))
  landcover <- NULL
  dominant <- NULL
  if (!is.null(lc$raster)) {
    landcover <- .safe_frame(extract_nlcd_area_covariates(buffers, lc$raster),
                             "NLCD areas")
    dominant <- .safe_frame(extract_nlcd_dominant(buffers, lc$raster),
                            "NLCD dominant class")
  } else {
    log_msg("  NLCD ", nlcd_year, " unavailable (", lc$error %||% "unknown",
            ") -- land-cover columns will be NA.")
  }

  wb <- tryCatch(fetch_waterbody_features(aoi),
                 error = function(e) list(waterbodies = NULL, rivers = NULL))
  fl <- tryCatch(fetch_hydro_features(aoi),
                 error = function(e) list(features = NULL))
  hydro <- .safe_frame(
    extract_hydro_area_covariates(buffers, wb$waterbodies, wb$rivers, fl$features),
    "hydro areas")
  river <- .safe_frame(extract_river12(features, wb$rivers), "River12")

  scalars <- list(
    dominant,
    river,
    .safe_frame(extract_dem_covariates(features), "DEM"),
    .safe_frame(extract_climate_covariates(
      features,
      months = getOption("rewicov.site_climate_months", c(1L, 7L)),
      variables = getOption("rewicov.site_climate_vars", c("pr", "t", "w"))),
      "climate"))

  list(landcover = landcover, hydro = hydro,
       scalars = .merge_by_uid(scalars))
}

#' Evaluate an extractor, turning an error into NULL (logged)
#'
#' The extractors are written to never throw, but site_covariates() runs
#' unattended in r-batch, so one more guard keeps a single bad source from
#' losing the other covariates for every site.
#' @noRd
.safe_frame <- function(expr, label) {
  tryCatch(expr, error = function(e) {
    log_msg("  WARNING: ", label, " failed: ", conditionMessage(e))
    NULL
  })
}

#' @noRd
.bind_or_null <- function(frames) {
  frames <- Filter(function(f) !is.null(f) && nrow(f) > 0, frames)
  if (length(frames) == 0) return(NULL)
  dplyr::bind_rows(frames)
}

#' Full-join a list of one-row-per-uid frames on uid
#' @noRd
.merge_by_uid <- function(frames) {
  frames <- Filter(function(f) !is.null(f) && nrow(f) > 0, frames)
  if (length(frames) == 0) return(NULL)
  Reduce(function(a, b) merge(a, b, by = "uid", all = TRUE), frames)
}

#' Pivot the per-buffer families, rename to CSV names, join the scalars
#' @noRd
.assemble_site_row <- function(uids, landcover_long, hydro_long, scalars) {
  out <- data.frame(uid = uids, stringsAsFactors = FALSE)
  scalar_frame <- .merge_by_uid(lapply(scalars, function(f) {
    if (is.null(f)) return(NULL)
    if ("River" %in% names(f)) names(f)[names(f) == "River"] <- "River12_ha"
    f
  }))
  if (!is.null(scalar_frame)) out <- merge(out, scalar_frame, by = "uid", all.x = TRUE)

  # The two families share base names (wetland, water), so they are pivoted
  # separately and renamed before joining.
  families <- list(landcover = landcover_long, hydro = hydro_long)
  for (family in names(families)) {
    long <- families[[family]]
    if (is.null(long)) next
    wide <- pivot_results_wide(long)
    names(wide) <- site_covariate_name(names(wide), family)
    out <- merge(out, wide, by = "uid", all.x = TRUE)
  }

  out <- out[match(uids, out$uid), , drop = FALSE]
  rownames(out) <- NULL
  out
}

#' Rename pivoted `<metric>_<buffer>` columns to predictor_definitions names
#'
#' The two per-buffer families share base names (NLCD `wetland`/`water`
#' aggregates and NHD `wetland`/`water` areas), so the family decides the
#' spelling:
#'
#' * `"hydro"`: no underscore, kilometres for whole-km scales
#'   (lake_3000 -> lake3, lake_400 -> lake400, streams_1600 -> streams1600);
#' * `"landcover"`: unchanged (`forest_1600`, `nlcd_41_400`), except urban and
#'   water at 12 km, which the CSV names urban_12 / water_12.
#'
#' @param name character pivoted column names
#' @param family "landcover" or "hydro"
#' @return character CSV-style names (`uid` and unsuffixed names unchanged)
#' @export
site_covariate_name <- function(name, family = c("landcover", "hydro")) {
  family <- match.arg(family)
  vapply(name, function(nm) {
    m <- regmatches(nm, regexec("^(.+)_([0-9]+)$", nm))[[1]]
    if (length(m) != 3) return(nm)
    metric <- m[2]
    scale_m <- as.numeric(m[3])
    if (family == "hydro" && metric %in% .HYDRO_METRICS) {
      return(paste0(metric, .scale_suffix(scale_m)))
    }
    if (family == "landcover" && metric %in% .LANDCOVER_12KM_ONLY &&
        scale_m == 12000) {
      return(paste0(metric, "_12"))
    }
    nm
  }, character(1), USE.NAMES = FALSE)
}

#' @noRd
.scale_suffix <- function(scale_m) {
  if (scale_m %% 1000 == 0) as.character(scale_m %/% 1000) else
    as.character(scale_m)
}

#' Buffer distance (metres) encoded in a site_covariates() column name
#'
#' The inverse of the naming in [site_covariate_name()]; 0 for site-level
#' (footprint) scalars such as `elevation` or `pr_07`.
#'
#' @param name character vector of column names
#' @return integer vector of buffer distances in metres
#' @export
site_covariate_buffer_m <- function(name) {
  vapply(name, function(nm) {
    if (nm == "River12_ha") return(12000L)
    if (grepl("^(pr|t|w)_[0-9]{2}$", nm)) return(0L)
    m <- regmatches(nm, regexec("^(urban|water)_12$", nm))[[1]]
    if (length(m)) return(12000L)
    hydro <- paste0("^(", paste(.HYDRO_METRICS, collapse = "|"), ")([0-9]+)$")
    m <- regmatches(nm, regexec(hydro, nm))[[1]]
    if (length(m) == 3) {
      d <- as.integer(m[3])
      return(if (d < 100L) d * 1000L else d)
    }
    m <- regmatches(nm, regexec("_([0-9]+)$", nm))[[1]]
    if (length(m) == 2) return(as.integer(m[2]))
    0L
  }, integer(1), USE.NAMES = FALSE)
}

#' Data source and source year of a site_covariates() column
#'
#' Used when the covariates are written to `covariates.site_covariate`.
#'
#' @param name character vector of column names
#' @param nlcd_year integer NLCD year used for the land-cover columns
#' @return data.frame(covariate, source, source_year)
#' @export
site_covariate_source <- function(name, nlcd_year = 2021L) {
  src <- vapply(name, function(nm) {
    if (nm %in% c("elevation", "ruggedIndx")) return("USGS 3DEP")
    if (nm == "facearea_ha") return("footprint geometry")
    if (nm %in% c("coastal", "Glakes20km")) return("Natural Earth")
    if (nm == "bcr") return("NABCI Bird Conservation Regions")
    if (nm %in% c("eco1", "eco2", "eco3")) return("CEC/EPA Ecoregions")
    if (grepl("^(pr|t|w)_[0-9]{2}$", nm)) return("CHELSA v2.1 1981-2010")
    hydro <- paste0("^(", paste(.HYDRO_METRICS, collapse = "|"), ")[0-9]+$")
    if (grepl(hydro, nm) || nm == "River12_ha") return("NHDPlus HR")
    paste0("NLCD ", nlcd_year)
  }, character(1), USE.NAMES = FALSE)
  year <- ifelse(startsWith(src, "NLCD"), as.integer(nlcd_year),
                 ifelse(startsWith(src, "CHELSA"), 2010L, NA_integer_))
  data.frame(covariate = name, source = src, source_year = as.integer(year),
             stringsAsFactors = FALSE)
}

#' Reshape site_covariates() output to the long warehouse layout
#'
#' One row per (uid, covariate) in the shape of `covariates.site_covariate`:
#' `buffer_m` is 0 for site-level values. Only numeric values are stored there,
#' so yes/no flags become 1/0 and labels (bcr, eco1-3, landcover) are dropped;
#' the model only uses numeric covariates.
#'
#' @param wide data.frame from [site_covariates()]
#' @param nlcd_year integer; defaults to the `"nlcd_year"` attribute of `wide`
#' @return data.frame(uid, covariate, buffer_m, value, source, source_year)
#' @export
site_covariates_long <- function(wide, nlcd_year = attr(wide, "nlcd_year")) {
  if (is.null(nlcd_year)) nlcd_year <- 2021L
  cols <- if (nrow(wide) > 0) setdiff(names(wide), "uid") else character(0)
  rows <- lapply(cols, function(col) {
    v <- wide[[col]]
    if (is.character(v) || is.factor(v)) {
      v <- as.character(v)
      if (!all(is.na(v) | v %in% c("yes", "no"))) return(NULL)
      v <- ifelse(is.na(v), NA_real_, as.numeric(v == "yes"))
    }
    data.frame(uid = wide$uid, covariate = col, value = as.numeric(v),
               stringsAsFactors = FALSE)
  })
  long <- dplyr::bind_rows(rows)
  if (nrow(long) == 0) {
    return(data.frame(uid = character(0), covariate = character(0),
                      buffer_m = integer(0), value = numeric(0),
                      source = character(0), source_year = integer(0)))
  }
  long$buffer_m <- site_covariate_buffer_m(long$covariate)
  srcs <- site_covariate_source(unique(long$covariate), nlcd_year)
  long <- merge(long, srcs, by = "covariate", all.x = TRUE, sort = FALSE)
  long[order(long$uid, long$covariate),
       c("uid", "covariate", "buffer_m", "value", "source", "source_year")]
}

#' Reshape long covariate rows (e.g. from the warehouse) back to wide
#'
#' @param long data.frame with `uid` (or another id column), `covariate`, `value`
#' @param id_col character id column name
#' @return data.frame, one row per id, one column per covariate
#' @export
site_covariates_wide <- function(long, id_col = "uid") {
  if (is.null(long) || nrow(long) == 0) {
    out <- data.frame(character(0), stringsAsFactors = FALSE)
    names(out) <- id_col
    return(out)
  }
  long <- as.data.frame(long)[, c(id_col, "covariate", "value")]
  wide <- tidyr::pivot_wider(long, id_cols = dplyr::all_of(id_col),
                             names_from = "covariate", values_from = "value",
                             values_fn = function(x) x[1])
  as.data.frame(wide)
}

#' Stable hash of a site and the settings its covariates depend on
#'
#' Coordinates are taken in EPSG:4326 rounded to 6 decimals (about 0.1 m), so
#' the same click or polygon hashes the same in the app and in r-batch. The
#' scales, NLCD year, footprint and SITE_COVARIATES_VERSION are part of the key.
#'
#' @param geom one-row sf/sfc
#' @param footprint_ha numeric or NULL
#' @param scales numeric buffer distances
#' @param nlcd_year integer
#' @return character sha256 hex digest
#' @export
site_geometry_hash <- function(geom, footprint_ha = NULL,
                               scales = c(400, 1600, 3000, 12000),
                               nlcd_year = 2021L) {
  g <- sf::st_geometry(geom)
  if (is.na(sf::st_crs(g))) sf::st_crs(g) <- sf::st_crs(4326)
  g <- sf::st_transform(sf::st_zm(g, drop = TRUE), sf::st_crs(4326))
  if (length(g) != 1) stop("site_geometry_hash: expects exactly one geometry")
  xy <- sf::st_coordinates(g)[, c("X", "Y"), drop = FALSE]
  fp <- if (is.null(footprint_ha) || is.na(footprint_ha)) "NA" else
    formatC(as.numeric(footprint_ha), digits = 6, format = "f")
  key <- paste(
    SITE_COVARIATES_VERSION,
    as.character(sf::st_geometry_type(g)),
    paste(formatC(round(xy, 6), digits = 6, format = "f"), collapse = ","),
    fp,
    paste(sort(unique(as.numeric(scales))), collapse = ","),
    as.integer(nlcd_year),
    sep = "|")
  digest::digest(key, algo = "sha256", serialize = FALSE)
}

#' site_covariates() with a per-site disk cache
#'
#' Each site's row is stored as `<hash>.rds` under `cache_dir`, keyed by
#' [site_geometry_hash()]. The Shiny app and the r-batch job share the
#' `r_cache` volume, so a site computed by either is reused by both. Only the
#' cache misses are computed (together, so they still share downloads).
#'
#' @inheritParams site_covariates
#' @param cache_dir directory for the per-site RDS files
#' @return as [site_covariates()], plus attribute `"geom_hash"` (one per row)
#'   and `"cache_hit"` (logical, one per row)
#' @export
site_covariates_cached <- function(geom_sf, footprint_ha = NULL,
                                   scales = c(400, 1600, 3000, 12000),
                                   nlcd_year = 2021L,
                                   cache_dir = rewicov_cache_dir("site_covariates")) {
  sites <- .as_site_sf(geom_sf)
  n <- nrow(sites)
  fp <- if (is.null(footprint_ha)) rep(NA_real_, n) else as.numeric(footprint_ha)
  if (length(fp) == 1L) fp <- rep(fp, n)
  hashes <- vapply(seq_len(n), function(i) {
    site_geometry_hash(sites[i, ], fp[i], scales, nlcd_year)
  }, character(1))
  paths <- file.path(cache_dir, paste0(hashes, ".rds"))

  rows <- vector("list", n)
  hit <- logical(n)
  for (i in seq_len(n)) {
    if (file.exists(paths[i])) {
      cached <- tryCatch(readRDS(paths[i]), error = function(e) NULL)
      if (is.data.frame(cached) && nrow(cached) == 1) {
        cached$uid <- sites$uid[i]
        rows[[i]] <- cached
        hit[i] <- TRUE
      }
    }
  }

  miss <- which(!hit)
  if (length(miss) > 0) {
    fresh <- site_covariates(sites[miss, ], footprint_ha = fp[miss],
                             scales = scales, nlcd_year = nlcd_year)
    for (j in seq_along(miss)) {
      i <- miss[j]
      row <- fresh[j, , drop = FALSE]
      rows[[i]] <- row
      # A row computed while a service was down is returned (the caller can
      # still use what it got) but not cached, so the next request retries
      # instead of serving the gap forever.
      if (site_covariates_complete(row)) .write_rds_atomic(row, paths[i])
    }
  }

  out <- dplyr::bind_rows(rows)
  out <- as.data.frame(out)
  rownames(out) <- NULL
  attr(out, "nlcd_year") <- as.integer(nlcd_year)
  attr(out, "geom_hash") <- hashes
  attr(out, "cache_hit") <- hit
  out
}

#' Did the core sources answer for these sites?
#'
#' The simulation model needs land cover and elevation; climate, regions and
#' hydrography are optional. A row lacking either core source is "degraded":
#' usable for display, but neither cached nor stored in the warehouse.
#'
#' @param wide data.frame from [site_covariates()]
#' @return logical, one per row
#' @export
site_covariates_complete <- function(wide) {
  wide <- as.data.frame(wide)
  if (nrow(wide) == 0) return(logical(0))
  lc_cols <- grep("^nlcd_[0-9]+_[0-9]+$", names(wide), value = TRUE)
  has_lc <- if (length(lc_cols)) {
    rowSums(!is.na(as.matrix(wide[, lc_cols, drop = FALSE]))) > 0
  } else rep(FALSE, nrow(wide))
  has_elev <- if ("elevation" %in% names(wide)) !is.na(wide$elevation) else
    rep(FALSE, nrow(wide))
  as.logical(has_lc & has_elev)
}

#' Write an RDS so a concurrent reader never sees a partial file
#' @noRd
.write_rds_atomic <- function(object, path) {
  tmp <- paste0(path, ".tmp", Sys.getpid())
  ok <- tryCatch({
    saveRDS(object, tmp)
    file.rename(tmp, path)
  }, error = function(e) {
    log_msg("  Cache write failed (non-fatal): ", conditionMessage(e))
    FALSE
  })
  if (!isTRUE(ok) && file.exists(tmp)) unlink(tmp)
  invisible(isTRUE(ok))
}
