# Spatial Extraction Logic for R Shiny App
# This script handles feature ingestion, API interactions (USGS/NRCan), and covariate extraction.

library(sf)
library(terra)
library(dplyr)
library(tidyr)
library(httr)
library(terrainr)
library(landscapemetrics)
library(tools)
library(rnaturalearth)
library(rnaturalearthdata)

# Disable s2 globally. s2 enforces strict validity on geographic-CRS geometries
# and refuses to operate on self-intersecting / broken polygons, which makes
# st_make_valid() and other repair operations fail before they can do their
# job. GEOS (used when s2 is off) is permissive and lets st_make_valid()
# actually fix the issues. All projected-CRS operations downstream are
# unaffected by this setting.
sf::sf_use_s2(FALSE)

# NLCD Land Cover years available via MRLC WCS
NLCD_AVAILABLE_YEARS <- c(2001L, 2004L, 2006L, 2008L, 2011L, 2013L, 2016L, 2019L, 2021L)

#' Resolve NLCD years relative to a reference year
#'
#' Maps a user-supplied reference year to the closest available NLCD year(s)
#' before ("pre") and/or after ("post") that year.
#'
#' @param reference_year Integer, the user's reference year
#' @param direction Character vector, one or both of "pre", "post"
#' @return Named list with elements "pre" and/or "post", each an integer NLCD
#'   year or NULL if no valid year exists in that direction
resolve_nlcd_years <- function(reference_year, direction = c("pre", "post")) {
  result <- list()
  if ("pre" %in% direction) {
    candidates <- NLCD_AVAILABLE_YEARS[NLCD_AVAILABLE_YEARS <= reference_year]
    result$pre <- if (length(candidates) > 0) max(candidates) else NULL
  }
  if ("post" %in% direction) {
    candidates <- NLCD_AVAILABLE_YEARS[NLCD_AVAILABLE_YEARS >= reference_year]
    result$post <- if (length(candidates) > 0) min(candidates) else NULL
  }
  result
}

# Lazy-loaded country boundaries (fetched on first use, not at module load)
.country_boundaries_cache <- NULL

# ---------------------------------------------------------------------------
# Console logging helper
# ---------------------------------------------------------------------------

#' Log a message to the R console with a timestamp
#' @param ... Passed to paste0
log_msg <- function(...) {
  msg <- paste0(...)
  message(format(Sys.time(), "[%H:%M:%S] "), msg)
}

#' Retry a function call with exponential backoff
#' @param fn Function to call (no arguments)
#' @param max_attempts Maximum number of attempts
#' @param label Human-readable label for log messages
#' @return The function's return value, or rethrows the last error
retry_with_backoff <- function(fn, max_attempts = 3, label = "request") {
  for (attempt in seq_len(max_attempts)) {
    result <- tryCatch(fn(), error = function(e) e)
    if (!inherits(result, "error")) return(result)
    if (attempt < max_attempts) {
      wait <- min(2^(attempt - 1), 10)
      log_msg("  ", label, " attempt ", attempt, " failed: ", result$message,
              " — retrying in ", wait, "s ...")
      Sys.sleep(wait)
    } else {
      stop(result)
    }
  }
}

# ---------------------------------------------------------------------------
# Feature Ingestion
# ---------------------------------------------------------------------------

#' Ingest Spatial Features from Various Formats
#' @param file_paths Vector of file paths (datapath)
#' @param original_names Vector of original file names
#' @return A combined sf object with unique identifiers
ingest_features <- function(file_paths, original_names = basename(file_paths)) {
  all_features <- list()

  # Group files by their base name (without extension)
  file_info <- data.frame(path = file_paths, name = original_names, stringsAsFactors = FALSE) %>%
    mutate(base = file_path_sans_ext(name),
           ext = tolower(file_ext(name)))

  unique_bases <- unique(file_info$base)
  log_msg("Ingesting ", length(unique_bases), " file group(s): ",
          paste(unique_bases, collapse = ", "))

  for (base_name in unique_bases) {
    # Filter files belonging to this group
    group_files <- file_info %>% filter(base == base_name)

    # Identify if it's a shapefile group, KMZ, ZIP, or GeoJSON
    main_file <- group_files %>%
      filter(ext %in% c("shp", "kmz", "zip", "geojson", "kml")) %>% slice(1)

    if (nrow(main_file) == 0) {
      log_msg("  Skipping '", base_name, "' — no recognised spatial file extension.")
      next
    }

    f_path <- main_file$path
    fname  <- main_file$name
    ext    <- main_file$ext

    log_msg("  Reading '", fname, "' (", toupper(ext), ") ...")

    f_feat <- tryCatch({
      if (ext == "kmz") {
        tmp_dir <- file.path(tempdir(), paste0("kmz_unzip_", base_name))
        dir.create(tmp_dir, showWarnings = FALSE)
        unzip(f_path, exdir = tmp_dir)
        kml_files <- list.files(tmp_dir, pattern = "\\.kml$", full.names = TRUE, recursive = TRUE)
        if (length(kml_files) > 0) st_read(kml_files[1], quiet = TRUE) else NULL

      } else if (ext == "zip") {
        tmp_dir <- file.path(tempdir(), paste0("zip_unzip_", base_name))
        dir.create(tmp_dir, showWarnings = FALSE)
        unzip(f_path, exdir = tmp_dir)
        shp_files <- list.files(tmp_dir, pattern = "\\.shp$", full.names = TRUE, recursive = TRUE)
        if (length(shp_files) > 0) st_read(shp_files[1], quiet = TRUE) else NULL

      } else if (ext == "shp") {
        # For raw SHP + DBF + SHX + PRJ, we MUST put them in the same directory
        # Shiny puts them in different temp folders normally
        tmp_dir <- file.path(tempdir(), paste0("shp_group_", base_name))
        dir.create(tmp_dir, showWarnings = FALSE)
        for (j in seq_len(nrow(group_files))) {
          file.copy(group_files$path[j], file.path(tmp_dir, group_files$name[j]), overwrite = TRUE)
        }
        st_read(file.path(tmp_dir, fname), quiet = TRUE)

      } else if (ext == "kml") {
        # KML: select first layer explicitly (GDAL may expose multiple layers).
        layers <- tryCatch(st_layers(f_path)$name, error = function(e) character(0))
        feat <- if (length(layers) > 0) {
          st_read(f_path, layer = layers[1], quiet = TRUE)
        } else {
          st_read(f_path, quiet = TRUE)
        }
        # KML <MultiGeometry> may parse as GEOMETRYCOLLECTION; extract polygons.
        # st_collection_extract can change row count, so rebuild via rbind.
        gc_mask <- st_geometry_type(feat) == "GEOMETRYCOLLECTION"
        if (any(gc_mask)) {
          extracted <- st_collection_extract(feat[gc_mask, ], "POLYGON")
          feat <- rbind(feat[!gc_mask, ], extracted)
        }
        feat

      } else {
        # GeoJSON and other directly readable formats
        st_read(f_path, quiet = TRUE)
      }
    }, error = function(e) {
      log_msg("  ERROR reading '", fname, "': ", e$message)
      NULL
    })

    if (is.null(f_feat) || nrow(f_feat) == 0) {
      log_msg("  WARNING: '", fname, "' produced 0 features, skipping.")
      next
    }

    log_msg("  Read ", nrow(f_feat), " features from '", fname, "'.")

    # Drop Z/M dimensions — KML/KMZ files carry Z coordinates that corrupt
    # s2 geometry operations (st_convex_hull produces NA bounding boxes)
    f_feat <- st_zm(f_feat, drop = TRUE)

    # Ensure CRS is set if missing
    if (is.na(st_crs(f_feat))) {
      log_msg("  WARNING: Missing CRS for '", base_name, "', assuming WGS84.")
      st_crs(f_feat) <- st_crs(4326)
    }

    # Convert non-polygon geometries to polygons
    geom_types <- unique(st_geometry_type(f_feat))
    if (any(c("POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING") %in% geom_types)) {
      log_msg("  Non-polygon geometries detected (",
              paste(geom_types, collapse = ", "),
              "), converting via 1 m buffer ...")
      orig_crs <- st_crs(f_feat)
      f_feat <- f_feat %>%
        st_transform(st_crs(5070)) %>%
        st_buffer(dist = 1) %>%
        st_transform(orig_crs)
    }

    # Normalize to MULTIPOLYGON and add identifiers.
    # Validity is NOT auto-corrected here — the Shiny layer detects invalid
    # geometries and lets the user apply st_make_valid() via a UI button.
    f_feat <- tryCatch(
      st_cast(f_feat, "MULTIPOLYGON"),
      error = function(e) {
        log_msg("  WARNING: st_cast to MULTIPOLYGON failed (",
                e$message, "); keeping original geometry types.")
        f_feat
      })
    f_feat <- f_feat %>%
      mutate(source_file = fname,
             feature_id = seq_len(n()),
             uid = paste0(base_name, "_", feature_id))

    log_msg("  Done — ", nrow(f_feat), " MULTIPOLYGON feature(s) for '", base_name, "'.")

    all_features[[base_name]] <- f_feat
  }

  if (length(all_features) == 0) return(NULL)

  # rbind.sf requires identical columns. Different uploaded files (e.g. two
  # shapefiles with unrelated attribute schemas) will fail the naive bind, so
  # fall back to the identifier columns every group is guaranteed to share.
  combined <- tryCatch(
    do.call(rbind, all_features),
    error = function(e) {
      log_msg("  File attribute schemas differ (", e$message,
              "); keeping only shared identifier columns.")
      keep <- c("source_file", "feature_id", "uid")
      do.call(rbind, lapply(all_features, function(f) f[, keep]))
    })

  # Reproject to the canonical working CRS (EPSG:5070, NAD83 / Conus Albers).
  # Uploads are normalised to this equal-area projection BEFORE any buffering or
  # area-sensitive extraction; the Shiny layer reprojects to EPSG:4326 only at
  # the leaflet draw boundary.
  src_crs <- st_crs(combined)
  src_lbl <- if (is.na(src_crs)) "unknown" else
    if (!is.na(src_crs$epsg)) paste0("EPSG:", src_crs$epsg) else src_crs$input
  log_msg("Source CRS of combined features: ", src_lbl,
          " — reprojecting to EPSG:5070 ...")
  combined <- tryCatch(
    st_transform(combined, st_crs(5070)),
    error = function(e) {
      log_msg("  WARNING: reprojection to EPSG:5070 failed (", e$message,
              "); keeping source CRS ", src_lbl, ".")
      combined
    })

  log_msg("Ingestion complete: ", nrow(combined), " total features (EPSG:5070).")
  return(st_as_sf(combined))
}

# ---------------------------------------------------------------------------
# Buffering
# ---------------------------------------------------------------------------

#' Create Multi-Scale Cumulative Buffer Disks
#'
#' Each buffer zone is the full disk produced by buffering the original polygon
#' outward by the given distance — i.e. everything *within* `s` metres of the
#' feature, INCLUDING the feature's own interior. This matches the CSV variable
#' semantics ("within X m of turbines"). A scale of 0 returns the original
#' polygon footprint itself (used for footprint-scoped, per-feature metrics).
#'
#' @param features sf object
#' @param scales Vector of buffer scales in meters (0 = polygon footprint only)
#' @param target_crs CRS to use for buffering (default NAD83 Albers 5070)
#' @return A list of sf objects (one per scale)
generate_buffers <- function(features, scales = c(400, 1600, 3000, 12000), target_crs = 5070) {
  log_msg("Generating buffers at ", length(scales), " scale(s): ",
          paste(scales, "m", collapse = ", "), " ...")
  features_proj <- st_transform(features, st_crs(target_crs))
  features_proj <- st_make_valid(features_proj)

  buffers <- lapply(scales, function(s) {
    if (s == 0) {
      log_msg("  Scale 0 m — using original polygons.")
      b <- features_proj %>% mutate(buffer_scale = 0)
    } else {
      log_msg("  Buffering ", nrow(features_proj), " features at ", s, " m (cumulative disk) ...")
      # Full disk including the feature interior — everything within s metres.
      disk <- st_buffer(features_proj, dist = s)
      b <- st_make_valid(disk) %>% mutate(buffer_scale = s)
    }
    return(b)
  })

  names(buffers) <- as.character(scales)
  log_msg("Buffers generated.")
  return(buffers)
}

# ---------------------------------------------------------------------------
# AOI clustering  (broad-upload download optimisation)
# ---------------------------------------------------------------------------

#' Partition features into spatially-connected AOI clusters
#'
#' A wide-extent upload (features hundreds of km apart) would otherwise be
#' downloaded as ONE area-of-interest spanning every feature — requesting vast
#' amounts of raster/vector data for the empty space between feature groups.
#' This dissolves the largest-scale buffer disks into their connected components:
#' features whose disks overlap or even touch fall in the same cluster, while
#' spatially separate groups become separate clusters. Each cluster is then
#' downloaded over its own tight bounding box.
#'
#' The assignment is computed on the LARGEST buffer scale and is scale-invariant:
#' every smaller-scale disk is a strict subset of the largest, so a feature's
#' cluster never changes with scale.
#'
#' @param largest_buffer sf object (one row per uid) at the max buffer scale
#' @return list(assignments = data.frame(uid, cluster), n_clusters = integer,
#'   components = sfc of dissolved component polygons)
compute_aoi_clusters <- function(largest_buffer) {
  n <- nrow(largest_buffer)
  if (n == 0) {
    return(list(assignments = data.frame(uid = character(0), cluster = integer(0)),
                n_clusters = 0L, components = NULL))
  }

  buf <- st_make_valid(largest_buffer)

  # Trivial case: a single feature is always its own (sole) cluster. Also spares
  # st_union/st_cast on degenerate input.
  if (n == 1) {
    return(list(assignments = data.frame(uid = buf$uid, cluster = 1L,
                                         stringsAsFactors = FALSE),
                n_clusters = 1L, components = st_geometry(buf)))
  }

  # Dissolve overlapping/touching disks into connected components. st_union
  # merges them into one geometry; casting to POLYGON splits that back into the
  # N separate continuous pieces (= the clusters).
  dissolved <- st_cast(st_union(st_geometry(buf)), "POLYGON")
  n_comp <- length(dissolved)

  # Assign each feature to exactly ONE component by MAX OVERLAP AREA. Raw
  # st_intersects would match two components that meet at a single point and
  # duplicate a uid downstream, so we pick the component the buffer shares the
  # most area with.
  hits <- st_intersects(st_geometry(buf), dissolved)
  cluster <- integer(n)
  for (i in seq_len(n)) {
    cand <- hits[[i]]
    if (length(cand) == 0) {
      # Shouldn't happen (a disk always lies within its own component), but guard.
      cluster[i] <- NA_integer_
    } else if (length(cand) == 1) {
      cluster[i] <- cand
    } else {
      areas <- vapply(cand, function(c_idx) {
        inter <- suppressWarnings(st_intersection(st_geometry(buf)[i], dissolved[c_idx]))
        if (length(inter) == 0) 0 else as.numeric(sum(st_area(inter)))
      }, numeric(1))
      cluster[i] <- cand[which.max(areas)]
    }
  }

  # Any unassigned (NA) feature falls back to a nearest-component assignment so
  # every uid always maps to a cluster.
  if (anyNA(cluster)) {
    na_idx <- which(is.na(cluster))
    nearest <- st_nearest_feature(st_geometry(buf)[na_idx], dissolved)
    cluster[na_idx] <- nearest
  }

  # Renumber cluster ids to a dense 1..k sequence in first-appearance order.
  cluster <- match(cluster, unique(cluster))

  assignments <- data.frame(uid = buf$uid, cluster = as.integer(cluster),
                            stringsAsFactors = FALSE)
  # Contract: exactly one row per uid.
  stopifnot(nrow(assignments) == n, !anyNA(assignments$cluster))

  list(assignments = assignments,
       n_clusters = length(unique(cluster)),
       components = dissolved)
}

#' Subset every buffer scale to a set of uids
#'
#' Returns a new named buffer list (same scale names as the input) containing
#' only the rows whose uid is in `uids`. Used to run the existing per-buffer
#' extraction functions against a single cluster.
#'
#' @param buffers Named list of sf objects (one per buffer scale)
#' @param uids Character vector of uids to keep
#' @return Named list of sf objects, filtered to `uids`
subset_buffers <- function(buffers, uids) {
  lapply(buffers, function(b) b[b$uid %in% uids, , drop = FALSE])
}

# ---------------------------------------------------------------------------
# Prefetch envelope helpers (cluster-aware)
# ---------------------------------------------------------------------------
# A prefetched raster entry is now cluster-aware:
#   list(clusters = list(<per-cluster> list(raster=, error=, nlcd_year=)),
#        error = <summary string>)
# Vector entries keep their existing shape ($features / $waterbodies / ...),
# combined across clusters into a single sf. These accessors centralise the
# shape so failure detection, extraction and overlays don't re-implement it.

#' List the non-NULL SpatRasters across all clusters of a prefetch entry
#' @param x a prefetched entry
#' @return list of SpatRaster (possibly empty)
pf_cluster_rasters <- function(x) {
  if (is.null(x)) return(list())
  if (!is.null(x$clusters)) {
    rs <- lapply(x$clusters, function(cl) cl$raster)
    return(rs[!vapply(rs, is.null, logical(1))])
  }
  # Backward-compatible: a plain single-raster entry.
  if (!is.null(x$raster)) list(x$raster) else list()
}

#' Does a prefetch entry carry any usable data (raster in any cluster, or
#' vector features)?
#' @param x a prefetched entry
#' @return logical
pf_has_data <- function(x) {
  if (is.null(x)) return(FALSE)
  if (length(pf_cluster_rasters(x)) > 0) return(TRUE)
  # Vector / predictor-module payloads.
  any(vapply(c("features", "waterbodies", "rivers", "flowlines"),
             function(k) !is.null(x[[k]]), logical(1)))
}

#' Run a per-buffer raster extraction function across every cluster of a
#' prefetch entry and bind the LONG results.
#'
#' For each cluster: subset the buffers to that cluster's uids, call `extract_fn`
#' with that cluster's raster, and bind_rows the per-cluster long frames. Because
#' clusters partition the uids into disjoint sets, the bound result is identical
#' to what a single all-features raster would have produced — so the downstream
#' merge/pivot logic is unchanged.
#'
#' @param extract_fn function(buffers, raster, ...) returning a long data.frame
#' @param pf_entry a cluster-aware prefetch entry
#' @param buffers the full named buffer list
#' @param assignments data.frame(uid, cluster) from compute_aoi_clusters()
#' @param ... passed through to extract_fn
#' @return bound long data.frame (or NULL if no cluster produced rows)
extract_raster_over_clusters <- function(extract_fn, pf_entry, buffers,
                                          assignments, ...) {
  if (is.null(pf_entry) || is.null(pf_entry$clusters)) return(NULL)
  parts <- list()
  for (i in seq_along(pf_entry$clusters)) {
    r <- pf_entry$clusters[[i]]$raster
    if (is.null(r)) next
    uids <- assignments$uid[assignments$cluster == i]
    if (length(uids) == 0) next
    cluster_buffers <- subset_buffers(buffers, uids)
    part <- tryCatch(extract_fn(cluster_buffers, r, ...),
                     error = function(e) {
                       log_msg("  cluster ", i, " extraction failed: ", e$message)
                       NULL
                     })
    if (!is.null(part) && nrow(part) > 0) parts[[length(parts) + 1]] <- part
  }
  if (length(parts) == 0) return(NULL)
  dplyr::bind_rows(parts)
}

# ---------------------------------------------------------------------------
# Country boundaries
# ---------------------------------------------------------------------------

#' Get Country Boundaries for US and Canada (lazy-loaded, cached after first call)
#' @return sf object containing US and Canada boundaries
get_country_boundaries <- function() {
  if (is.null(.country_boundaries_cache)) {
    log_msg("Loading country boundaries (one-time) ...")
    .country_boundaries_cache <<- ne_countries(
      country = c("united states of america", "canada"),
      scale = "medium", returnclass = "sf"
    ) %>% st_transform(st_crs(4326))
  }
  .country_boundaries_cache
}

# ---------------------------------------------------------------------------
# WCS helpers
# ---------------------------------------------------------------------------

#' Safely read a WCS response as a SpatRaster
#' @param response httr response object
#' @param tmp_tif path where the response was written
#' @return SpatRaster or NULL
safe_read_wcs_response <- function(response, tmp_tif) {
  if (status_code(response) != 200) {
    log_msg("  WCS request failed — HTTP ", status_code(response))
    return(NULL)
  }
  ctype <- headers(response)[["content-type"]]
  if (!is.null(ctype) && grepl("xml|html", ctype, ignore.case = TRUE)) {
    log_msg("  WCS returned non-raster content (", ctype, "), likely an error.")
    return(NULL)
  }
  fsize <- file.size(tmp_tif)
  log_msg("  Downloaded ", round(fsize / 1024), " KB.")
  tryCatch(rast(tmp_tif), error = function(e) {
    log_msg("  Failed to read raster from WCS response: ", e$message)
    NULL
  })
}

#' Determine whether an AOI falls within Canada
#' @param aoi_ll sf object in WGS84
#' @return logical
is_aoi_in_canada <- function(aoi_ll) {
  boundaries <- get_country_boundaries()
  aoi_centroid <- st_centroid(st_union(aoi_ll))
  canada_bound <- boundaries %>% filter(grepl("Canada", name, ignore.case = TRUE))
  length(st_intersects(aoi_centroid, canada_bound)[[1]]) > 0
}

# ---------------------------------------------------------------------------
# Raster cache
# ---------------------------------------------------------------------------

# Session-level raster cache stored in temp directory
.raster_cache_dir <- file.path(tempdir(), "spatcov_raster_cache")
dir.create(.raster_cache_dir, showWarnings = FALSE, recursive = TRUE)

#' Build a deterministic cache key from dataset name + bbox + resolution
#' @param dataset character
#' @param bbox numeric vector (xmin, ymin, xmax, ymax)
#' @param resolution numeric, meters per pixel (included in key so different
#'   resolutions don't collide)
#' @return file path to the cached .tif
cache_path_for <- function(dataset, bbox, resolution = 10) {
  key <- paste0(dataset, "_",
                paste(round(as.numeric(bbox), 5), collapse = "_"),
                "_", resolution, "m",
                ".tif")
  file.path(.raster_cache_dir, key)
}

#' Check if a cached raster exists and is readable
#' @param path file path
#' @return SpatRaster or NULL
read_cached_raster <- function(path) {
  if (file.exists(path) && file.size(path) > 100) {
    tryCatch({
      r <- rast(path)
      log_msg("  Cache HIT — loaded from ", basename(path))
      r
    }, error = function(e) NULL)
  } else {
    NULL
  }
}

# ---------------------------------------------------------------------------
# Dataset download  (phase 1 — prefetch)
# ---------------------------------------------------------------------------

#' Human-readable label for a dataset variable
#' @param var character
#' @return character
dataset_label <- function(var) {
  switch(var,
         elevation      = "Elevation (3DEP / CDEM)",
         landcover      = "Land Cover (NLCD)",
         landcover_pre  = "Land Cover Pre (NLCD)",
         landcover_post = "Land Cover Post (NLCD)",
         hydro          = "Hydrography (NHDPlus HR)",
         structures     = "Structures (USGS / CanVec)",
         transportation = "Transportation (USGS TNM)",
         var)
}

#' Build the CSV export column name for a metric at a given buffer scale
#'
#' Centralises the `[variable]_[buffer]` naming convention so later stages can
#' reuse a single seam instead of re-implementing string concatenation. This is
#' intentionally minimal — a naming registry stub, not a full mapping table.
#'
#' @param metric character — the base metric / variable name
#' @param buffer integer/character buffer scale, or NULL for footprint-scoped
#'   (per-feature) scalars that carry no buffer suffix
#' @return character column name (`metric` when buffer is NULL, else
#'   `paste0(metric, "_", buffer)`)
csv_column_name <- function(metric, buffer = NULL) {
  if (is.null(buffer)) metric else paste0(metric, "_", buffer)
}

#' Download (or load from cache) a single raster dataset
#'
#' @param aoi sf object — the largest buffer extent
#' @param dataset character — variable name
#' @return list(raster = SpatRaster | NULL, error = character | NULL)
#' @param resolution Pixel resolution in meters for terrainr services (default 10).
#'   Lower values produce finer grids but dramatically increase download size
#'   and risk connection timeouts. 10 m is appropriate for buffer-scale zonal
#'   means; 1 m should only be used for very small AOIs.
fetch_raster_snippet <- function(aoi, dataset, resolution = 10, nlcd_year = 2021L) {
  # Get bbox in WGS84

  aoi_ll <- st_transform(aoi, st_crs(4326))
  bbox   <- st_bbox(aoi_ll)

  if (any(is.na(bbox)) || any(is.infinite(bbox))) {
    log_msg("  Invalid bounding box — cannot fetch ", dataset, ".")
    return(list(raster = NULL, error = "Invalid bounding box"))
  }

  # Check cache first (include year in key for landcover to avoid collisions)
  cache_dataset <- if (dataset == "landcover") paste0("landcover_", nlcd_year) else dataset
  cpath <- cache_path_for(cache_dataset, bbox, resolution)
  cached <- read_cached_raster(cpath)
  if (!is.null(cached)) return(list(raster = cached, error = NULL))

  is_canada <- is_aoi_in_canada(aoi_ll)
  log_msg("  Region: ", ifelse(is_canada, "Canada", "USA"))

  raster_obj <- NULL
  err_msg    <- NULL

  # --- elevation ---
  if (dataset == "elevation") {
    if (!is_canada) {
      # Primary: terrainr REST tiles; Fallback: direct USGS WCS 1.0.0
      log_msg("  Downloading US elevation via terrainr (3DEP) at ", resolution, " m/px ...")
      tryCatch({
        res <- retry_with_backoff(function() {
          get_tiles(aoi_ll, services = "elevation", output_prefix = tempfile(),
                    resolution = resolution)
        }, max_attempts = 3, label = "3DEP elevation")
        tile_files <- unlist(res)
        log_msg("  Received ", length(tile_files), " tile(s).")
        if (length(tile_files) == 1) {
          raster_obj <- rast(tile_files)
        } else {
          tiles <- lapply(tile_files, rast)
          ref <- tiles[[1]]
          tiles <- lapply(tiles, function(t) {
            if (!all(res(t) == res(ref))) terra::resample(t, ref) else t
          })
          raster_obj <- terra::mosaic(sprc(tiles))
        }
        log_msg("  Elevation raster: ", ncol(raster_obj), "x", nrow(raster_obj), " px")
      }, error = function(e) {
        log_msg("  terrainr failed: ", e$message, " — trying WCS fallback ...")
      })

      # WCS fallback if terrainr failed
      if (is.null(raster_obj)) {
        log_msg("  Attempting USGS 3DEP WCS 1.0.0 fallback ...")
        tryCatch({
          bbox_str <- paste(bbox["xmin"], bbox["ymin"], bbox["xmax"], bbox["ymax"], sep = ",")
          # Convert resolution from meters to approximate degrees
          res_deg  <- resolution / 111320
          req_url  <- paste0(
            "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer",
            "?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage",
            "&COVERAGE=DEP3Elevation",
            "&CRS=EPSG:4326&FORMAT=GeoTIFF",
            "&RESX=", format(res_deg, scientific = FALSE),
            "&RESY=", format(res_deg, scientific = FALSE),
            "&BBOX=", bbox_str)
          tmp_tif <- tempfile(fileext = ".tif")
          log_msg("  WCS GET (truncated): ", substr(req_url, 1, 120), " ...")
          res_wcs <- retry_with_backoff(function() {
            GET(req_url, write_disk(tmp_tif, overwrite = TRUE),
                progress("down"), timeout(120))
          }, max_attempts = 3, label = "3DEP WCS fallback")
          raster_obj <- safe_read_wcs_response(res_wcs, tmp_tif)
          if (!is.null(raster_obj)) {
            log_msg("  WCS fallback SUCCESS: ", ncol(raster_obj), "x", nrow(raster_obj), " px")
          } else {
            err_msg <- "USGS 3DEP: both terrainr and WCS fallback failed"
          }
        }, error = function(e) {
          err_msg <<- paste0("USGS 3DEP (all methods): ", e$message)
          log_msg("  WCS fallback also FAILED — ", e$message)
        })
      }
    } else {
      # Canadian elevation: NRCan HRDEM via datacube WCS 1.1.1
      log_msg("  Downloading Canadian elevation (HRDEM DTM) via NRCan datacube WCS ...")
      tryCatch({
        # WCS 1.1.1: BOUNDINGBOX uses lat/lon order for EPSG:4326
        bbox_wcs <- paste(bbox["ymin"], bbox["xmin"], bbox["ymax"], bbox["xmax"],
                          "urn:ogc:def:crs:EPSG::4326", sep = ",")
        res_deg  <- resolution / 111320
        req_url  <- paste0(
          "https://datacube.services.geo.ca/ows/elevation",
          "?SERVICE=WCS&VERSION=1.1.1&REQUEST=GetCoverage",
          "&IDENTIFIER=dtm",
          "&FORMAT=image/geotiff",
          "&BOUNDINGBOX=", bbox_wcs,
          "&GridBaseCRS=urn:ogc:def:crs:EPSG::4326",
          "&GridType=urn:ogc:def:method:WCS:1.1:2dSimpleGrid",
          "&GridOffsets=-", format(res_deg, scientific = FALSE),
          ",", format(res_deg, scientific = FALSE))
        tmp_tif <- tempfile(fileext = ".tif")
        log_msg("  WCS GET (truncated): ", substr(req_url, 1, 120), " ...")
        res_wcs <- retry_with_backoff(function() {
          GET(req_url, write_disk(tmp_tif, overwrite = TRUE),
              progress("down"), timeout(120))
        }, max_attempts = 3, label = "NRCan HRDEM")
        raster_obj <- safe_read_wcs_response(res_wcs, tmp_tif)
        if (!is.null(raster_obj)) {
          log_msg("  HRDEM DTM raster: ", ncol(raster_obj), "x", nrow(raster_obj), " px")
        } else {
          err_msg <- "NRCan HRDEM WCS returned no valid raster"
        }
      }, error = function(e) {
        err_msg <<- paste0("NRCan HRDEM: ", e$message)
        log_msg("  FAILED — ", err_msg)
      })
    }

  # --- landcover ---
  } else if (dataset == "landcover") {
    if (!is_canada) {
      coverage_name <- paste0("NLCD_", nlcd_year, "_Land_Cover_L48")
      log_msg("  Downloading NLCD ", nlcd_year, " land cover via WCS 1.0.0 ...")
      wcs_url  <- paste0("https://www.mrlc.gov/geoserver/mrlc_display/",
                         coverage_name, "/wcs")
      # Request in EPSG:5070 (NAD83 / Conus Albers) — NLCD's native equal-area
      # grid. This returns 30 m square metric cells, so the downstream landscape
      # metrics (CA, PLAND, ED, PD, AREA_*) are computed in real area/length
      # units. Fetching in EPSG:4326 would yield degree-sized cells and make
      # every area/edge metric meaningless. For projected CRSs, WCS 1.0.0 BBOX
      # is easting/northing (xmin,ymin,xmax,ymax) — same axis order as before.
      aoi_5070  <- st_transform(aoi, st_crs(5070))
      bbox_5070 <- st_bbox(aoi_5070)
      bbox_str  <- paste(bbox_5070["xmin"], bbox_5070["ymin"],
                         bbox_5070["xmax"], bbox_5070["ymax"], sep = ",")
      # Pin the output to NLCD's native 30 m grid via RESX/RESY. Using WIDTH/HEIGHT
      # instead lets GeoServer snap to a coarser grid (~40 m); RESX/RESY=30 returns
      # exact 30 m square cells aligned to the source raster.
      req_url <- paste0(wcs_url, "?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage",
                        "&COVERAGE=", coverage_name,
                        "&CRS=EPSG:5070&RESPONSE_CRS=EPSG:5070&BBOX=", bbox_str,
                        "&RESX=30&RESY=30",
                        "&FORMAT=GeoTIFF")
      tmp_tif <- tempfile(fileext = ".tif")
      log_msg("  GET ", req_url)
      # Wrap in retry/tryCatch like every other fetch path. A bare GET() that
      # throws (DNS, reset, timeout) would otherwise propagate out of the prefetch
      # loop and silently abort the entire run for all datasets.
      tryCatch({
        res <- retry_with_backoff(function() {
          GET(req_url, write_disk(tmp_tif, overwrite = TRUE),
              progress("down"), timeout(120))
        }, max_attempts = 3, label = paste0("NLCD ", nlcd_year, " WCS"))
        raster_obj <- safe_read_wcs_response(res, tmp_tif)
        if (is.null(raster_obj)) {
          err_msg <- paste0("NLCD ", nlcd_year, " WCS returned no valid raster")
        } else {
          log_msg("  NLCD ", nlcd_year, " raster: ", ncol(raster_obj), "x",
                  nrow(raster_obj), " px")
        }
      }, error = function(e) {
        err_msg <<- paste0("NLCD ", nlcd_year, " WCS: ", e$message)
        log_msg("  FAILED — ", err_msg)
      })
    } else {
      err_msg <- "Canadian land cover WCS not yet implemented"
      log_msg("  ", err_msg)
    }

  # --- hydro (handled separately via fetch_hydro_features) ---
  } else if (dataset == "hydro") {
    err_msg <- "Hydrography uses vector fetch — call fetch_hydro_features() instead"
    log_msg("  ", err_msg)

  # --- transportation (handled separately via fetch_transport_features) ---
  } else if (dataset == "transportation") {
    err_msg <- "Transportation uses vector fetch — call fetch_transport_features() instead"
    log_msg("  ", err_msg)

  # --- structures ---
  } else if (dataset == "structures") {
    if (!is_canada) {
      service_name <- "structures"
      log_msg("  Downloading US ", dataset, " via terrainr (", service_name, ") at ", resolution, " m/px ...")
      tryCatch({
        res <- retry_with_backoff(function() {
          get_tiles(aoi_ll, services = service_name, output_prefix = tempfile(),
                    resolution = resolution)
        }, max_attempts = 3, label = service_name)
        tile_files <- unlist(res)
        log_msg("  Received ", length(tile_files), " tile(s).")
        if (length(tile_files) == 1) {
          raster_obj <- rast(tile_files)
        } else {
          tiles <- lapply(tile_files, rast)
          ref <- tiles[[1]]
          tiles <- lapply(tiles, function(t) {
            if (!all(res(t) == res(ref))) terra::resample(t, ref) else t
          })
          raster_obj <- terra::mosaic(sprc(tiles))
        }
        log_msg("  ", dataset, " raster: ", ncol(raster_obj), "x", nrow(raster_obj), " px")
      }, error = function(e) {
        err_msg <<- paste0("terrainr ", service_name, ": ", e$message)
        log_msg("  FAILED — ", err_msg)
      })
    } else {
      err_msg <- paste0("Canadian ", dataset,
                        " — NRCan GeoGratis WCS has been decommissioned; no replacement available yet")
      log_msg("  ", err_msg)
    }
  } else {
    err_msg <- paste0("Unknown dataset: ", dataset)
    log_msg("  ", err_msg)
  }

  # --- Normalise to the canonical working CRS (EPSG:5070) ---
  # All buffering and area-sensitive extraction operate in NAD83 / Conus Albers.
  # Sources we control are requested in 5070 directly (landcover WCS); sources
  # whose output grid we don't control (terrainr 3DEP/structures tiles, NRCan
  # WCS) are reprojected here, once, before caching — so the cache and every
  # downstream consumer can assume 5070. Categorical rasters use nearest-
  # neighbour to preserve class codes; continuous rasters use bilinear.
  if (!is.null(raster_obj)) {
    cur_code <- tryCatch(terra::crs(raster_obj, describe = TRUE)$code,
                         error = function(e) NA_character_)
    if (is.na(cur_code) || cur_code != "5070") {
      method <- if (is_categorical_dataset(dataset)) "near" else "bilinear"
      log_msg("  Reprojecting ", dataset, " raster to EPSG:5070 (", method,
              ") for area-sensitive extraction ...")
      raster_obj <- tryCatch(
        terra::project(raster_obj, "EPSG:5070", method = method),
        error = function(e) {
          log_msg("  WARNING: reprojection to EPSG:5070 failed (", e$message,
                  "); keeping source CRS.")
          raster_obj
        })
    } else {
      log_msg("  ", dataset, " raster already in EPSG:5070.")
    }
  }

  # Write to cache on success
  if (!is.null(raster_obj)) {
    tryCatch({
      writeRaster(raster_obj, cpath, overwrite = TRUE)
      log_msg("  Cached to ", basename(cpath))
    }, error = function(e) {
      log_msg("  Cache write failed (non-fatal): ", e$message)
    })
  }

  list(raster = raster_obj, error = err_msg)
}

#' Prefetch all requested datasets, returning status for each
#'
#' @param aoi sf object — the largest buffer extent
#' @param datasets character vector of variable names
#' @return named list: each element is list(raster, error)
prefetch_datasets <- function(aoi, datasets, resolution = 10) {
  log_msg("=== Prefetch phase: ", length(datasets), " dataset(s) at ",
          resolution, " m/px ===")
  results <- list()
  for (i in seq_along(datasets)) {
    ds <- datasets[i]
    log_msg("[", i, "/", length(datasets), "] Fetching ", dataset_label(ds), " ...")
    results[[ds]] <- fetch_raster_snippet(aoi, ds, resolution = resolution)
    status <- if (!is.null(results[[ds]]$raster)) "OK" else "FAILED"
    log_msg("[", i, "/", length(datasets), "] ", dataset_label(ds), " — ", status)
  }
  log_msg("=== Prefetch complete ===")
  results
}

# ---------------------------------------------------------------------------
# Zonal Extraction  (phase 2)
# ---------------------------------------------------------------------------

#' Perform Zonal Extraction across Multiple Buffers
#' @param buffers List of sf objects (buffers)
#' @param raster_obj SpatRaster snippet
#' @param dataset_name Name of the dataset for column prefixing
#' @return A data frame of results
extract_covariates <- function(buffers, raster_obj, dataset_name) {
  if (is.null(raster_obj)) return(NULL)

  log_msg("Extracting '", dataset_name, "' across ", length(buffers), " buffer scale(s) ...")

  results_list <- list()
  r_crs <- crs(raster_obj)
  n_scales <- length(buffers)

  # Pre-transform all buffer scales once
  bufs_proj <- lapply(buffers, function(buf) st_transform(buf, st_crs(r_crs)))

  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_proj <- bufs_proj[[scale]]
    stats    <- terra::extract(raster_obj, vect(buf_proj), fun = mean, na.rm = TRUE)

    res_df <- data.frame(
      uid = buf$uid,
      buffer_scale = as.numeric(scale),
      value = stats[, 2]
    )
    colnames(res_df)[3] <- paste0(dataset_name, "_mean")

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
    results_list[[scale]] <- res_df
  }

  log_msg("Extraction of '", dataset_name, "' complete.")
  return(bind_rows(results_list))
}

# ---------------------------------------------------------------------------
# Wide export reshape  (export boundary)
# ---------------------------------------------------------------------------

#' Pivot a LONG results frame to WIDE (one row per shape) for CSV export
#'
#' The extraction pipeline produces LONG data frames — one row per
#' (`id_col` x `buffer_col`) with one column per metric. The CSV export schema
#' (see data/example/predictor_definitions.csv) is instead ONE ROW PER shape,
#' with per-buffer metrics spread into `[variable]_[buffer]` columns
#' (e.g. `elevation_mean_400`, `elevation_mean_1600`).
#'
#' Rows where `buffer_col == 0` represent footprint-scoped / per-feature scalars
#' (the original polygon footprint). These are emitted WITHOUT a buffer suffix
#' (plain `<column>`, never `<column>_0`). The scale>0 rows are pivoted with the
#' `<column>_<buffer>` suffix, and the two are full-joined on `id_col`. If a
#' metric appears in both the scale-0 and scale>0 subsets, both forms survive
#' (scalar unsuffixed + per-buffer) — though in practice a metric is one or the
#' other. Columns that are entirely NA for a scale are still emitted (value NA).
#'
#' @param long_df data.frame in long format
#' @param id_col character — the per-shape identifier column (default "uid")
#' @param buffer_col character — the buffer-scale column (default "buffer_scale")
#' @return A plain data.frame, one row per `id_col`, `id_col` first
pivot_results_wide <- function(long_df, id_col = "uid", buffer_col = "buffer_scale") {
  if (is.null(long_df) || nrow(long_df) == 0) return(long_df)

  long_df <- as.data.frame(long_df)
  value_cols <- setdiff(names(long_df), c(id_col, buffer_col))

  # Coerce buffer scale to integer so column suffixes read "400" not "400.0".
  buf <- long_df[[buffer_col]]
  long_df[[buffer_col]] <- as.integer(round(as.numeric(buf)))

  is_zero <- long_df[[buffer_col]] == 0 & !is.na(long_df[[buffer_col]])

  # --- scale > 0 subset: pivot with <column>_<buffer> suffixes ---
  wide_pos <- NULL
  pos_df <- long_df[!is_zero, , drop = FALSE]
  if (nrow(pos_df) > 0) {
    wide_pos <- tidyr::pivot_wider(
      pos_df,
      id_cols   = dplyr::all_of(id_col),
      names_from  = dplyr::all_of(buffer_col),
      values_from = dplyr::all_of(value_cols),
      names_glue  = paste0("{.value}_{", buffer_col, "}"),
      names_sort  = TRUE
    )
    wide_pos <- as.data.frame(wide_pos)
  }

  # --- scale == 0 subset: footprint scalars, kept unsuffixed, one row per id ---
  wide_zero <- NULL
  zero_df <- long_df[is_zero, , drop = FALSE]
  if (nrow(zero_df) > 0) {
    zero_df[[buffer_col]] <- NULL
    # Collapse to one row per id (footprint metrics are per-feature scalars).
    # first_non_na keeps an entirely-NA metric as NA rather than erroring.
    first_non_na <- function(x) {
      x <- x[!is.na(x)]
      if (length(x) > 0) x[1] else NA
    }
    wide_zero <- zero_df %>%
      dplyr::group_by(dplyr::across(dplyr::all_of(id_col))) %>%
      dplyr::summarise(dplyr::across(dplyr::everything(), first_non_na),
                       .groups = "drop") %>%
      as.data.frame()
  }

  # --- combine ---
  if (is.null(wide_pos)) {
    out <- wide_zero
  } else if (is.null(wide_zero)) {
    out <- wide_pos
  } else {
    out <- dplyr::full_join(wide_zero, wide_pos, by = id_col)
  }

  # id_col first
  out <- out[, c(id_col, setdiff(names(out), id_col)), drop = FALSE]
  rownames(out) <- NULL
  out
}

# ---------------------------------------------------------------------------
# Terrain / landform helpers (continuous elevation rasters)
# ---------------------------------------------------------------------------

#' Check whether a dataset is an elevation/terrain surface
#' @param dataset character
#' @return logical
is_terrain_dataset <- function(dataset) {
  dataset == "elevation"
}

#' Available terrain (landform) metrics for elevation rasters.
#'
#' Each entry: `id` (UI value), `label`, the terra::terrain surface it derives
#' from (`terrain = NULL` means the elevation surface itself), and `col` — the
#' column suffix appended after the dataset name.
#' @return list of metric definitions
available_terrain_metrics <- function() {
  list(
    list(id = "elev_mean",      label = "Mean elevation",
         terrain = NULL,        col = "mean"),
    list(id = "slope_mean",     label = "Mean slope (degrees)",
         terrain = "slope",     col = "slope_mean"),
    list(id = "roughness_mean", label = "Topographic roughness",
         terrain = "roughness", col = "roughness_mean")
  )
}

#' Extract terrain (landform) covariates from an elevation raster across buffers
#'
#' Derives the requested terrain surfaces (slope, roughness) from the DEM via
#' terra::terrain(), then computes the zonal mean of each surface — plus mean
#' elevation itself — within every buffer polygon.
#'
#' The DEM is expected to already be in the canonical working CRS (EPSG:5070,
#' metres) by the time it reaches here — fetch_raster_snippet() reprojects every
#' raster source to 5070 before caching. Slope/roughness are only meaningful on
#' such a planar metric grid; a defensive reprojection guards the rare case of a
#' geographic DEM slipping through.
#'
#' @param buffers Named list of sf objects (one per buffer scale)
#' @param raster_obj SpatRaster elevation surface (DEM)
#' @param dataset_name Character label for column prefixing (e.g. "elevation")
#' @param metric_ids Character vector of ids from available_terrain_metrics()
#' @return data.frame with uid, buffer_scale, and one mean column per metric
extract_terrain_covariates <- function(buffers, raster_obj, dataset_name,
                                       metric_ids = c("elev_mean", "slope_mean",
                                                      "roughness_mean")) {
  if (is.null(raster_obj)) return(NULL)
  if (length(metric_ids) == 0) return(NULL)

  defs <- Filter(function(d) d$id %in% metric_ids, available_terrain_metrics())
  if (length(defs) == 0) return(NULL)

  log_msg("Extracting terrain metrics for '", dataset_name, "' across ",
          length(buffers), " buffer scale(s): ",
          paste(vapply(defs, function(d) d$id, character(1)), collapse = ", "))

  # Use only the first band as the elevation surface.
  dem <- raster_obj[[1]]

  # Defensive: slope/roughness need a planar metric grid. Rasters should already
  # be EPSG:5070, but reproject if a geographic DEM somehow reaches here.
  needs_derivative <- any(vapply(defs, function(d) !is.null(d$terrain), logical(1)))
  if (needs_derivative && sf::st_is_longlat(sf::st_crs(crs(dem)))) {
    log_msg("  DEM is geographic — reprojecting to EPSG:5070 for slope/roughness ...")
    dem <- tryCatch(
      terra::project(dem, "EPSG:5070"),
      error = function(e) {
        log_msg("  WARNING: DEM reprojection failed (", e$message,
                "); slope/roughness may be inaccurate.")
        dem
      })
  }

  # Build the surface for each requested metric.
  surfaces <- list()
  for (d in defs) {
    if (is.null(d$terrain)) {
      surfaces[[d$col]] <- dem
    } else {
      surfaces[[d$col]] <- tryCatch({
        if (d$terrain %in% c("slope", "aspect")) {
          terra::terrain(dem, v = d$terrain, unit = "degrees")
        } else {
          terra::terrain(dem, v = d$terrain)
        }
      }, error = function(e) {
        log_msg("  WARNING: terrain('", d$terrain, "') failed: ", e$message)
        NULL
      })
    }
  }
  surfaces <- surfaces[!vapply(surfaces, is.null, logical(1))]
  if (length(surfaces) == 0) return(NULL)

  r_crs <- crs(dem)
  bufs_proj <- lapply(buffers, function(buf) st_transform(buf, st_crs(r_crs)))

  results_list <- list()
  n_scales <- length(buffers)

  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_vect <- vect(bufs_proj[[scale]])
    res_df <- data.frame(uid = buf$uid, buffer_scale = as.numeric(scale),
                         stringsAsFactors = FALSE)

    for (col_suffix in names(surfaces)) {
      stats <- terra::extract(surfaces[[col_suffix]], buf_vect,
                              fun = mean, na.rm = TRUE)
      res_df[[paste0(dataset_name, "_", col_suffix)]] <- stats[, 2]
    }

    results_list[[scale]] <- res_df
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- bind_rows(results_list)
  log_msg("Terrain extraction of '", dataset_name, "' complete — ", nrow(out),
          " rows, ", ncol(out) - 2, " metric column(s).")
  return(out)
}

# ---------------------------------------------------------------------------
# Categorical dataset helpers
# ---------------------------------------------------------------------------

#' Check whether a dataset variable is categorical (e.g. land cover)
#' @param dataset character
#' @return logical
is_categorical_dataset <- function(dataset) {
  dataset %in% c("landcover", "landcover_pre", "landcover_post")
}

#' Extract landscape metrics for a categorical raster across buffers
#'
#' @param buffers Named list of sf objects (one per buffer scale)
#' @param raster_obj SpatRaster (categorical)
#' @param dataset_name Character label for column prefixing
#' @param metric_ids Character vector of metric IDs (e.g. "lsm_l_shdi")
#' @return A data.frame with uid, buffer_scale, and one column per metric
extract_landscape_metrics <- function(buffers, raster_obj, dataset_name,
                                      metric_ids = c("lsm_l_shdi", "lsm_l_pr",
                                                      "lsm_c_pland")) {
  if (is.null(raster_obj)) return(NULL)

  log_msg("Extracting landscape metrics for '", dataset_name,
          "' across ", length(buffers), " buffer scale(s) ...")
  log_msg("  Metrics: ", paste(metric_ids, collapse = ", "))

  r_crs  <- crs(raster_obj)
  results_list <- list()
  n_scales <- length(buffers)

  # Pre-transform all buffer scales once
  bufs_proj <- lapply(buffers, function(buf) st_transform(buf, st_crs(r_crs)))

  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_proj <- bufs_proj[[scale]]

    # Pre-crop raster to union of all features at this scale
    buf_union <- st_union(buf_proj)
    r_scale <- tryCatch({
      rc <- terra::crop(raster_obj, vect(buf_union))
      terra::mask(rc, vect(buf_union))
    }, error = function(e) {
      log_msg("    WARNING: pre-crop failed, using full raster: ", e$message)
      raster_obj
    })

    scale_rows <- list()

    for (fi in seq_len(nrow(buf_proj))) {
      feat <- buf_proj[fi, ]
      uid  <- feat$uid

      # Crop and mask pre-cropped raster to individual buffer polygon
      feat_vect <- vect(feat)
      r_crop <- tryCatch({
        rc <- terra::crop(r_scale, feat_vect)
        terra::mask(rc, feat_vect)
      }, error = function(e) {
        log_msg("    WARNING: crop/mask failed for ", uid, ": ", e$message)
        NULL
      })

      if (is.null(r_crop) || ncell(r_crop) < 4) {
        log_msg("    Skipping ", uid, " — too few cells after crop.")
        next
      }

      # Calculate requested metrics
      lsm_result <- tryCatch({
        calculate_lsm(r_crop, what = metric_ids, progress = FALSE, verbose = FALSE)
      }, error = function(e) {
        log_msg("    WARNING: calculate_lsm failed for ", uid, ": ", e$message)
        NULL
      })

      if (is.null(lsm_result) || nrow(lsm_result) == 0) next

      # Pivot: landscape-level metrics get one column each;
      # class-level metrics get columns like "metric_classNN"
      row_data <- data.frame(uid = uid, buffer_scale = as.numeric(scale),
                             stringsAsFactors = FALSE)

      for (r_i in seq_len(nrow(lsm_result))) {
        rec   <- lsm_result[r_i, ]
        m_id  <- paste0("lsm_", rec$level, "_", rec$metric)
        if (rec$level == "class") {
          col_name <- paste0(dataset_name, "_", m_id, "_c", rec$class)
        } else {
          col_name <- paste0(dataset_name, "_", m_id)
        }
        row_data[[col_name]] <- rec$value
      }

      scale_rows[[length(scale_rows) + 1]] <- row_data
    }

    if (length(scale_rows) > 0) {
      results_list[[scale]] <- bind_rows(scale_rows)
    }
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  if (length(results_list) == 0) {
    log_msg("Landscape metrics extraction produced no results.")
    return(NULL)
  }

  out <- bind_rows(results_list)
  log_msg("Landscape metrics extraction of '", dataset_name, "' complete — ",
          nrow(out), " rows, ", ncol(out) - 2, " metric columns.")
  return(out)
}

# ---------------------------------------------------------------------------
# Vector dataset helpers
# ---------------------------------------------------------------------------

#' Check whether a dataset is vector-based (not raster)
#' @param dataset character
#' @return logical
is_vector_dataset <- function(dataset) {
  dataset %in% c("hydro", "transportation")
}

# ---------------------------------------------------------------------------
# NHDPlus HR Hydrography (vector-based)
# ---------------------------------------------------------------------------

# NHDPlus HR ArcGIS REST MapServer
.nhdplus_hr_url <- "https://hydro.nationalmap.gov/arcgis/rest/services/NHDPlus_HR/MapServer"

# Cached layer ID for NetworkNHDFlowline (discovered on first use)
.nhdplus_flowline_layer_id <- NULL

#' Discover the NetworkNHDFlowline layer ID from the MapServer metadata
#' @return integer layer ID
get_nhdplus_flowline_layer <- function() {
  if (!is.null(.nhdplus_flowline_layer_id)) return(.nhdplus_flowline_layer_id)

  log_msg("  Discovering NHDPlus HR layer IDs ...")
  layer_id <- tryCatch({
    res <- GET(paste0(.nhdplus_hr_url, "?f=json"), timeout(30))
    if (status_code(res) != 200) stop("HTTP ", status_code(res))
    info <- content(res, "parsed")
    for (layer in info$layers) {
      if (grepl("NetworkNHDFlowline", layer$name, ignore.case = TRUE)) {
        log_msg("  Found NetworkNHDFlowline at layer ", layer$id)
        return(layer$id)
      }
    }
    log_msg("  WARNING: NetworkNHDFlowline not found in service layers, using layer 3")
    3L
  }, error = function(e) {
    log_msg("  WARNING: Could not query MapServer metadata (", e$message,
            "), using default layer 3")
    3L
  })

  .nhdplus_flowline_layer_id <<- layer_id
  layer_id
}

#' Fetch NHDPlus HR flowline features for an AOI via ArcGIS REST API
#'
#' Queries the USGS NHDPlus HR MapServer for NetworkNHDFlowline features
#' within the bounding box of the supplied AOI. Returns an sf LINESTRING
#' object with key VAA attributes including StreamOrde and StartFlag.
#'
#' @param aoi sf object — the largest buffer extent
#' @return list(features = sf | NULL, error = character | NULL)
fetch_hydro_features <- function(aoi) {
  aoi_ll <- st_transform(aoi, st_crs(4326))

  # Query envelope and returned geometry both in EPSG:5070 (inSR/outSR below) so
  # the flowlines arrive in the canonical working CRS and need no reprojection
  # before length calculations.
  bbox <- st_bbox(st_transform(aoi, st_crs(5070)))

  if (any(is.na(bbox)) || any(is.infinite(bbox))) {
    return(list(features = NULL, error = "Invalid bounding box"))
  }

  is_canada <- is_aoi_in_canada(aoi_ll)
  if (is_canada) {
    return(list(features = NULL,
                error = "Canadian hydrography (NHN) not yet available via this tool"))
  }

  log_msg("  Querying NHDPlus HR flowlines from USGS MapServer (EPSG:5070) ...")

  layer_id <- get_nhdplus_flowline_layer()
  base_url <- paste0(.nhdplus_hr_url, "/", layer_id, "/query")
  bbox_str <- paste(bbox["xmin"], bbox["ymin"], bbox["xmax"], bbox["ymax"], sep = ",")

  out_fields <- paste0("NHDPlusID,GNIS_Name,LengthKM,StreamOrde,StartFlag,",
                       "FType,FCode,StreamLeve,ArbolateSu,TotDASqKm")

  all_features <- list()
  offset <- 0
  page_size <- 2000
  # Hard cap on pages. If the service silently ignores resultOffset, every page
  # returns the same full set and nrow(page) < page_size never trips — without
  # this guard the loop runs forever and rbinds unbounded duplicates.
  max_pages <- 100

  repeat {
    tmp_geojson <- tempfile(fileext = ".geojson")

    res <- tryCatch(
      retry_with_backoff(function() {
        GET(base_url,
            query = list(
              where      = "1=1",
              geometry   = bbox_str,
              geometryType = "esriGeometryEnvelope",
              spatialRel = "esriSpatialRelIntersects",
              outFields  = out_fields,
              f          = "geojson",
              inSR       = "5070",
              outSR      = "5070",
              resultOffset      = offset,
              resultRecordCount = page_size
            ),
            write_disk(tmp_geojson, overwrite = TRUE),
            timeout(120))
      }, max_attempts = 3, label = "NHDPlus HR query"),
      error = function(e) e
    )

    if (inherits(res, "error")) {
      err <- paste0("NHDPlus HR query failed: ", res$message)
      log_msg("  ", err)
      if (length(all_features) > 0) break  # return partial results
      return(list(features = NULL, error = err))
    }

    if (status_code(res) != 200) {
      err <- paste0("NHDPlus HR query HTTP ", status_code(res))
      log_msg("  ", err)
      if (length(all_features) > 0) break
      return(list(features = NULL, error = err))
    }

    # Check for ArcGIS error response (JSON with "error" key)
    ctype <- headers(res)[["content-type"]]
    if (!is.null(ctype) && grepl("json", ctype, ignore.case = TRUE)) {
      raw_text <- readLines(tmp_geojson, n = 1, warn = FALSE)
      if (grepl('"error"', raw_text, fixed = TRUE) && !grepl('"features"', raw_text, fixed = TRUE)) {
        err <- "NHDPlus HR returned an error response"
        log_msg("  ", err)
        if (length(all_features) > 0) break
        return(list(features = NULL, error = err))
      }
    }

    page <- tryCatch(st_read(tmp_geojson, quiet = TRUE), error = function(e) {
      log_msg("  WARNING: Could not read GeoJSON page: ", e$message)
      NULL
    })

    if (is.null(page) || nrow(page) == 0) break

    all_features[[length(all_features) + 1]] <- page
    log_msg("    Page ", length(all_features), ": ", nrow(page),
            " flowlines (offset ", offset, ")")

    if (nrow(page) < page_size) break
    if (length(all_features) >= max_pages) {
      log_msg("  WARNING: hit ", max_pages, "-page cap; stopping pagination ",
              "(results may be truncated).")
      break
    }
    offset <- offset + page_size
  }

  if (length(all_features) == 0) {
    return(list(features = NULL, error = "No NHDPlus HR flowlines found in AOI"))
  }

  combined <- do.call(rbind, all_features)

  # Ensure line geometries only (drop any stray points from geometry collections)
  geom_types <- unique(st_geometry_type(combined))
  if (any(geom_types %in% c("GEOMETRYCOLLECTION"))) {
    combined <- st_collection_extract(combined, "LINESTRING")
  }

  # Normalize column names — ArcGIS GeoJSON returns lowercase field names
  # but we use the canonical mixed-case names from the NHDPlus HR data model
  name_map <- c(
    "nhdplusid"  = "NHDPlusID",
    "gnis_name"  = "GNIS_Name",
    "lengthkm"   = "LengthKM",
    "streamorde"  = "StreamOrde",
    "startflag"   = "StartFlag",
    "ftype"       = "FType",
    "fcode"       = "FCode",
    "streamleve"  = "StreamLeve",
    "arbolatesu"  = "ArbolateSu",
    "totdasqkm"   = "TotDASqKm"
  )
  current_names <- names(combined)
  lower_names   <- tolower(current_names)
  for (i in seq_along(current_names)) {
    if (lower_names[i] %in% names(name_map)) {
      names(combined)[i] <- name_map[lower_names[i]]
    }
  }

  log_msg("  NHDPlus HR: ", nrow(combined), " flowlines retrieved.")
  list(features = combined, error = NULL)
}

#' Extract hydrography metrics from NHDPlus HR flowlines across buffers
#'
#' Clips flowlines to each buffer polygon and calculates total length of
#' headwater streams (Strahler order 1) and non-headwater streams (order 2+).
#'
#' @param buffers Named list of sf objects (one per buffer scale)
#' @param flowlines sf object of NHDPlus HR flowlines
#' @return data.frame with uid, buffer_scale, and length columns (km)
extract_hydro_covariates <- function(buffers, flowlines) {
  if (is.null(flowlines) || nrow(flowlines) == 0) return(NULL)

  log_msg("Extracting hydrography across ", length(buffers), " buffer scale(s) ...")

  # Project to NAD83 / Conus Albers for accurate length calculations
  fl_proj <- st_transform(flowlines, 5070)
  fl_proj <- st_make_valid(fl_proj)
  results_list <- list()
  n_scales <- length(buffers)

  # Pre-transform all buffer scales once
  bufs_proj <- lapply(buffers, function(buf) {
    b <- st_transform(buf, 5070) %>% select(uid)
    st_make_valid(b)
  })

  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_proj <- bufs_proj[[scale]]

    # Clip flowlines to all buffer polygons at this scale
    clipped <- tryCatch({
      st_intersection(fl_proj, buf_proj)
    }, error = function(e) {
      log_msg("    WARNING: st_intersection failed: ", e$message)
      NULL
    })

    if (!is.null(clipped) && nrow(clipped) > 0) {
      # Extract only line geometries from any geometry collections
      geom_types <- unique(st_geometry_type(clipped))
      if (any(geom_types %in% c("GEOMETRYCOLLECTION"))) {
        clipped <- st_collection_extract(clipped, "LINESTRING")
      }

      # Recalculate length after clipping (meters -> km)
      clipped$clipped_length_km <- as.numeric(st_length(clipped)) / 1000

      # Classify: Strahler order 1 = headwater
      clipped$is_headwater <- !is.na(clipped$StreamOrde) & clipped$StreamOrde == 1

      # Aggregate by uid
      agg <- clipped %>%
        st_drop_geometry() %>%
        group_by(uid) %>%
        summarise(
          hydro_headwater_length_km    = sum(clipped_length_km[is_headwater], na.rm = TRUE),
          hydro_nonheadwater_length_km = sum(clipped_length_km[!is_headwater], na.rm = TRUE),
          hydro_total_length_km        = sum(clipped_length_km, na.rm = TRUE),
          hydro_stream_count           = n(),
          .groups = "drop"
        ) %>%
        mutate(buffer_scale = as.numeric(scale))
    } else {
      agg <- data.frame(uid = character(0), buffer_scale = numeric(0),
                        hydro_headwater_length_km = numeric(0),
                        hydro_nonheadwater_length_km = numeric(0),
                        hydro_total_length_km = numeric(0),
                        hydro_stream_count = integer(0))
    }

    # Ensure all uids are present (0 for features with no streams)
    missing_uids <- setdiff(buf$uid, agg$uid)
    if (length(missing_uids) > 0) {
      missing_df <- data.frame(
        uid = missing_uids,
        hydro_headwater_length_km    = 0,
        hydro_nonheadwater_length_km = 0,
        hydro_total_length_km        = 0,
        hydro_stream_count           = 0L,
        buffer_scale = as.numeric(scale)
      )
      agg <- bind_rows(agg, missing_df)
    }

    results_list[[scale]] <- agg
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- bind_rows(results_list)
  log_msg("Hydrography extraction complete — ", nrow(out), " rows.")
  return(out)
}

# ---------------------------------------------------------------------------
# USGS Transportation (vector-based)
# ---------------------------------------------------------------------------

# USGS Transportation MapServer — individual road layers under group 26
.transport_mapserver_url <- "https://carto.nationalmap.gov/arcgis/rest/services/transportation/MapServer"

# Layer definitions: id, slug (column prefix), human label
.transport_layers <- list(
  list(id = 29L, slug = "highway",     label = "Highways"),
  list(id = 30L, slug = "secondary",   label = "Secondary Roads"),
  list(id = 31L, slug = "connecting",  label = "Local Connecting Roads"),
  list(id = 32L, slug = "local",       label = "Local Roads"),
  list(id = 33L, slug = "ramp",        label = "Ramps"),
  list(id = 35L, slug = "fourwd",      label = "4WD Roads"),
  list(id = 37L, slug = "trail",       label = "Trails"),
  list(id = 38L, slug = "railroad",    label = "Railroads")
)

#' Fetch USGS Transportation features for an AOI via ArcGIS REST API
#'
#' Queries individual road layers with pagination (2000/page), tags each
#' feature with road_type slug and label, combines into single sf object.
#'
#' @param aoi sf object — the largest buffer extent
#' @return list(features = sf | NULL, error = character | NULL)
fetch_transport_features <- function(aoi) {
  aoi_ll <- st_transform(aoi, st_crs(4326))

  # Query envelope and returned geometry both in EPSG:5070 (inSR/outSR below) so
  # the road features arrive in the canonical working CRS.
  bbox <- st_bbox(st_transform(aoi, st_crs(5070)))

  if (any(is.na(bbox)) || any(is.infinite(bbox))) {
    return(list(features = NULL, error = "Invalid bounding box"))
  }

  if (is_aoi_in_canada(aoi_ll)) {
    return(list(features = NULL,
                error = "Canadian transportation data not yet available via this tool"))
  }

  log_msg("  Querying USGS Transportation MapServer (EPSG:5070) ...")
  bbox_str <- paste(bbox["xmin"], bbox["ymin"], bbox["xmax"], bbox["ymax"], sep = ",")

  all_features <- list()

  for (layer_def in .transport_layers) {
    layer_id   <- layer_def$id
    road_slug  <- layer_def$slug
    road_label <- layer_def$label
    base_url   <- paste0(.transport_mapserver_url, "/", layer_id, "/query")

    offset    <- 0
    page_size <- 2000
    layer_features <- list()
    # Hard cap on pages — guards against an infinite loop if the layer ignores
    # resultOffset (see fetch_hydro_features for the full rationale).
    max_pages <- 100

    repeat {
      tmp_geojson <- tempfile(fileext = ".geojson")

      res <- tryCatch(
        retry_with_backoff(function() {
          GET(base_url,
              query = list(
                where        = "1=1",
                geometry     = bbox_str,
                geometryType = "esriGeometryEnvelope",
                spatialRel   = "esriSpatialRelIntersects",
                outFields    = "objectid,name,tnmfrc,mtfcc_code,shape_Length",
                f            = "geojson",
                inSR         = "5070",
                outSR        = "5070",
                resultOffset      = offset,
                resultRecordCount = page_size
              ),
              write_disk(tmp_geojson, overwrite = TRUE),
              timeout(120))
        }, max_attempts = 3, label = paste("transport", road_slug)),
        error = function(e) e
      )

      if (inherits(res, "error")) {
        log_msg("    ", road_label, " query failed: ", res$message)
        break
      }

      if (status_code(res) != 200) {
        log_msg("    ", road_label, " HTTP ", status_code(res))
        break
      }

      # Check for ArcGIS error response
      ctype <- headers(res)[["content-type"]]
      if (!is.null(ctype) && grepl("json", ctype, ignore.case = TRUE)) {
        raw_text <- readLines(tmp_geojson, n = 1, warn = FALSE)
        if (grepl('"error"', raw_text, fixed = TRUE) && !grepl('"features"', raw_text, fixed = TRUE)) {
          log_msg("    ", road_label, " returned an error response")
          break
        }
      }

      page <- tryCatch(st_read(tmp_geojson, quiet = TRUE), error = function(e) {
        log_msg("    WARNING: Could not read GeoJSON page for ", road_label, ": ", e$message)
        NULL
      })

      if (is.null(page) || nrow(page) == 0) break

      page$road_type       <- road_slug
      page$road_type_label <- road_label
      layer_features[[length(layer_features) + 1]] <- page

      log_msg("    ", road_label, " page ", length(layer_features), ": ",
              nrow(page), " features (offset ", offset, ")")

      if (nrow(page) < page_size) break
      if (length(layer_features) >= max_pages) {
        log_msg("    WARNING: ", road_label, " hit ", max_pages,
                "-page cap; stopping pagination (results may be truncated).")
        break
      }
      offset <- offset + page_size
    }

    if (length(layer_features) > 0) {
      combined_layer <- do.call(rbind, layer_features)
      log_msg("    ", road_label, ": ", nrow(combined_layer), " total features")
      all_features[[road_slug]] <- combined_layer
    } else {
      log_msg("    ", road_label, ": 0 features (skipped)")
    }
  }

  if (length(all_features) == 0) {
    return(list(features = NULL, error = "No transportation features found in AOI"))
  }

  combined <- do.call(rbind, all_features)

  # Ensure line geometries only
  geom_types <- unique(st_geometry_type(combined))
  if (any(geom_types %in% c("GEOMETRYCOLLECTION"))) {
    combined <- st_collection_extract(combined, "LINESTRING")
  }

  log_msg("  Transportation: ", nrow(combined), " total features retrieved.")
  list(features = combined, error = NULL)
}

#' Extract transportation metrics from USGS road features across buffers
#'
#' Clips road features to each buffer polygon and calculates total length
#' by road type. Output is wide-format with one column per road type.
#'
#' @param buffers Named list of sf objects (one per buffer scale)
#' @param features sf object of transportation features with road_type column
#' @return data.frame with uid, buffer_scale, and length columns (km)
extract_transport_covariates <- function(buffers, features) {
  if (is.null(features) || nrow(features) == 0) return(NULL)

  log_msg("Extracting transportation across ", length(buffers), " buffer scale(s) ...")

  # Project once for accurate length calculations
  feat_proj <- st_transform(features, 5070)
  feat_proj <- st_make_valid(feat_proj)
  results_list <- list()
  n_scales <- length(buffers)

  # Pre-transform all buffer scales once
  bufs_proj <- lapply(buffers, function(buf) {
    b <- st_transform(buf, 5070) %>% select(uid)
    st_make_valid(b)
  })

  # All possible road type slugs
  all_slugs <- vapply(.transport_layers, function(x) x$slug, character(1))

  for (idx in seq_along(names(buffers))) {
    scale <- names(buffers)[idx]
    buf   <- buffers[[scale]]

    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " features) ...")

    buf_proj <- bufs_proj[[scale]]

    # Clip features to all buffer polygons at this scale
    clipped <- tryCatch({
      st_intersection(feat_proj, buf_proj)
    }, error = function(e) {
      log_msg("    WARNING: st_intersection failed: ", e$message)
      NULL
    })

    if (!is.null(clipped) && nrow(clipped) > 0) {
      # Extract only line geometries from geometry collections
      geom_types <- unique(st_geometry_type(clipped))
      if (any(geom_types %in% c("GEOMETRYCOLLECTION"))) {
        clipped <- st_collection_extract(clipped, "LINESTRING")
      }

      # Recalculate length after clipping (meters -> km)
      clipped$clipped_length_km <- as.numeric(st_length(clipped)) / 1000

      # Aggregate by uid x road_type
      agg <- clipped %>%
        st_drop_geometry() %>%
        group_by(uid, road_type) %>%
        summarise(length_km = sum(clipped_length_km, na.rm = TRUE),
                  .groups = "drop")

      # Pivot to wide format
      agg_wide <- tidyr::pivot_wider(
        agg, names_from = road_type, values_from = length_km,
        names_prefix = "transport_", names_sort = TRUE,
        values_fill = 0
      )

      # Ensure all expected columns exist
      for (slug in all_slugs) {
        col <- paste0("transport_", slug, "_length_km")
        old_col <- paste0("transport_", slug)
        if (old_col %in% names(agg_wide)) {
          names(agg_wide)[names(agg_wide) == old_col] <- col
        } else if (!(col %in% names(agg_wide))) {
          agg_wide[[col]] <- 0
        }
      }

      # Add total and segment count
      length_cols <- grep("^transport_.*_length_km$", names(agg_wide), value = TRUE)
      agg_wide$transport_total_length_km <- rowSums(agg_wide[, length_cols, drop = FALSE])

      seg_count <- clipped %>%
        st_drop_geometry() %>%
        group_by(uid) %>%
        summarise(transport_segment_count = n(), .groups = "drop")
      agg_wide <- merge(agg_wide, seg_count, by = "uid", all.x = TRUE)

      agg_wide$buffer_scale <- as.numeric(scale)
    } else {
      # Empty result with all columns
      agg_wide <- data.frame(uid = character(0), buffer_scale = numeric(0))
      for (slug in all_slugs) {
        agg_wide[[paste0("transport_", slug, "_length_km")]] <- numeric(0)
      }
      agg_wide$transport_total_length_km <- numeric(0)
      agg_wide$transport_segment_count   <- integer(0)
    }

    # Ensure all uids are present (0 for features with no roads)
    missing_uids <- setdiff(buf$uid, agg_wide$uid)
    if (length(missing_uids) > 0) {
      missing_df <- data.frame(uid = missing_uids, buffer_scale = as.numeric(scale),
                               stringsAsFactors = FALSE)
      for (slug in all_slugs) {
        missing_df[[paste0("transport_", slug, "_length_km")]] <- 0
      }
      missing_df$transport_total_length_km <- 0
      missing_df$transport_segment_count   <- 0L
      agg_wide <- bind_rows(agg_wide, missing_df)
    }

    results_list[[scale]] <- agg_wide
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- bind_rows(results_list)
  log_msg("Transportation extraction complete — ", nrow(out), " rows.")
  return(out)
}

# ---------------------------------------------------------------------------
# Predictor modules (auto-sourced)
# ---------------------------------------------------------------------------
# Each new CSV-driven predictor group (regions, climate, hydro-area, CEC land
# cover, proximity flags, DEM metrics) lives in its own file under
# src/modules/*.R. They are sourced HERE — after every core helper above is
# defined — so module code can freely call log_msg(), retry_with_backoff(),
# get_country_boundaries(), the raster-cache helpers, etc.
#
# The path is resolved for both run contexts: the Shiny app sources this file
# with the working directory at src/ (so "modules" exists), while the test
# harness sources it from the project root (so "src/modules" exists).
local({
  module_dir <- if (dir.exists("src/modules")) "src/modules" else
    if (dir.exists("modules")) "modules" else NULL
  if (!is.null(module_dir)) {
    for (mod in sort(list.files(module_dir, pattern = "\\.R$", full.names = TRUE))) {
      log_msg("Loading predictor module: ", basename(mod))
      source(mod, local = FALSE)
    }
  }
})
