# ===========================================================================
# Hydro-Area predictor module
# ===========================================================================
#
# Surface-area hydrography predictors derived from the USGS NHDPlus HR
# ArcGIS REST MapServer (same server as the flowline fetch in
# extraction-logic.R). Two polygon layers are used:
#
#   * Layer 8  NHDArea       — wide/"large" rivers (FType 460 StreamRiver)
#   * Layer 9  NHDWaterbody  — lakes, ponds, reservoirs, wetlands
#
# Verified layer ids and fields (curl `.../NHDPlus_HR/MapServer?f=json`):
#   layer 8 NHDArea      : ftype, fcode, areasqkm, gnis_name, nhdplusid  (polygon)
#   layer 9 NHDWaterbody : ftype, fcode, areasqkm, gnis_name, nhdplusid  (polygon)
#
# This module is part of the rewicov package (alongside extraction-logic.R), so it may call the
# core helpers directly: log_msg(), retry_with_backoff(), is_aoi_in_canada(),
# fetch_hydro_features(), and the `.nhdplus_hr_url` constant.
#
# Emitted BASE column names (no buffer suffix — the supervisor pivot appends
# `_<buffer_meters>`):
#   lake, pond, wetland (ha) ; streams (m) ; stillw (ha) ; water (ha)
# Scalar (separate return): River (ha)
#
# All areas are computed in EPSG:5070 (NAD83 / Conus Albers, equal-area):
#   ha = as.numeric(st_area(intersection)) / 10000
#
# US scope only. Canadian AOIs return empty/NULL results with a logged note.
# ===========================================================================

# --- NHDPlus HR polygon layer ids (verified) -------------------------------
.nhd_waterbody_layer_id <- 9L   # NHDWaterbody (lakes, ponds, reservoirs, wetlands)
.nhd_area_layer_id      <- 8L   # NHDArea      (large / double-line rivers)

# --- NHD FType groupings ---------------------------------------------------
# NHDWaterbody FTypes of interest:
.ftype_lakepond  <- 390L   # LakePond
.ftype_reservoir <- 436L   # Reservoir
.ftype_swampmarsh <- 466L  # SwampMarsh (wetland)
# NHDArea FType of interest:
.ftype_streamriver <- 460L # StreamRiver (wide, mapped-as-polygon river surface)

# --- lake-vs-pond split ----------------------------------------------------
# NHD lumps lakes and ponds together under FType 390 (LakePond) and does not
# flag which is which. We apply a documented surface-area cutoff: a LakePond
# feature whose TOTAL surface area is >= this many hectares is treated as a
# "lake", otherwise a "pond". 4 ha (0.04 km^2, ~10 acres) is a commonly used
# limnological working threshold separating ponds from lakes. Reservoirs
# (FType 436) are man-made impoundments and are always counted as lakes.
# Classification uses each feature's intrinsic total area (the `areasqkm`
# attribute), NOT the clipped-within-buffer area, so a large lake straddling
# a buffer edge is still a lake.
.lake_pond_threshold_ha <- 4

# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

#' Page an NHDPlus HR polygon layer over an AOI bounding box
#'
#' Internal helper mirroring the pagination logic of fetch_hydro_features():
#' queries a MapServer polygon layer for features intersecting `bbox_str`,
#' pulling GeoJSON pages in EPSG:5070. Returns an sf polygon object or NULL.
#'
#' @param bbox_str character "xmin,ymin,xmax,ymax" in EPSG:5070
#' @param layer_id integer MapServer layer id
#' @param label character short label for logging
#' @param page_size integer records per page (default 2000 = layer max)
#' @param max_pages integer hard cap on pages (guards infinite loops)
#' @return sf object (EPSG:5070) or NULL
.fetch_nhd_polygon_layer <- function(bbox_str, layer_id, label,
                                     page_size = 2000, max_pages = 100) {
  base_url   <- paste0(.nhdplus_hr_url, "/", layer_id, "/query")
  out_fields <- "nhdplusid,gnis_name,areasqkm,ftype,fcode"

  all_pages <- list()
  offset    <- 0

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
              outFields    = out_fields,
              f            = "geojson",
              inSR         = "5070",
              outSR        = "5070",
              resultOffset      = offset,
              resultRecordCount = page_size
            ),
            write_disk(tmp_geojson, overwrite = TRUE),
            timeout(120))
      }, max_attempts = 3, label = paste("NHD", label, "query")),
      error = function(e) e
    )

    if (inherits(res, "error")) {
      log_msg("    ", label, " query failed: ", res$message)
      break  # return whatever we have (possibly none)
    }
    if (status_code(res) != 200) {
      log_msg("    ", label, " HTTP ", status_code(res))
      break
    }

    # ArcGIS may return an error JSON with HTTP 200
    ctype <- headers(res)[["content-type"]]
    if (!is.null(ctype) && grepl("json", ctype, ignore.case = TRUE)) {
      raw_text <- tryCatch(readLines(tmp_geojson, n = 1, warn = FALSE),
                           error = function(e) "")
      if (grepl('"error"', raw_text, fixed = TRUE) &&
          !grepl('"features"', raw_text, fixed = TRUE)) {
        log_msg("    ", label, " returned an error response")
        break
      }
    }

    page <- tryCatch(st_read(tmp_geojson, quiet = TRUE),
                     error = function(e) {
                       log_msg("    WARNING: could not read ", label,
                               " GeoJSON page: ", e$message)
                       NULL
                     })

    if (is.null(page) || nrow(page) == 0) break

    all_pages[[length(all_pages) + 1]] <- page
    log_msg("    ", label, " page ", length(all_pages), ": ", nrow(page),
            " feature(s) (offset ", offset, ")")

    if (nrow(page) < page_size) break
    if (length(all_pages) >= max_pages) {
      log_msg("    WARNING: ", label, " hit ", max_pages,
              "-page cap; results may be truncated.")
      break
    }
    offset <- offset + page_size
  }

  if (length(all_pages) == 0) return(NULL)

  combined <- tryCatch(do.call(rbind, all_pages), error = function(e) {
    log_msg("    WARNING: could not combine ", label, " pages: ", e$message)
    NULL
  })
  if (is.null(combined)) return(NULL)

  # ArcGIS GeoJSON returns lowercase field names; keep them lowercase and
  # ensure the ones we depend on exist.
  names(combined) <- tolower(names(combined))

  # Extract polygon geometry from any geometry collections
  gtypes <- unique(st_geometry_type(combined))
  if (any(gtypes %in% "GEOMETRYCOLLECTION")) {
    combined <- tryCatch(st_collection_extract(combined, "POLYGON"),
                         error = function(e) combined)
  }

  combined
}

#' Fetch NHDPlus HR waterbody and river polygons for an AOI
#'
#' Queries NHDWaterbody (layer 9) and NHDArea (layer 8) for polygon features
#' intersecting the AOI bounding box, returned in EPSG:5070. US scope only.
#'
#' @param aoi sf object — the largest buffer extent
#' @return list(waterbodies = sf | NULL, rivers = sf | NULL, error = chr | NULL)
#' @export
fetch_waterbody_features <- function(aoi) {
  result <- list(waterbodies = NULL, rivers = NULL, error = NULL)

  bbox <- tryCatch(st_bbox(st_transform(aoi, st_crs(5070))),
                   error = function(e) NULL)
  if (is.null(bbox) || any(is.na(bbox)) || any(is.infinite(bbox))) {
    result$error <- "Invalid bounding box"
    log_msg("  fetch_waterbody_features: ", result$error)
    return(result)
  }

  aoi_ll <- tryCatch(st_transform(aoi, st_crs(4326)), error = function(e) NULL)
  if (!is.null(aoi_ll) && isTRUE(is_aoi_in_canada(aoi_ll))) {
    result$error <- "Canadian hydrography (waterbody areas) not available via this tool"
    log_msg("  ", result$error, " — returning empty.")
    return(result)
  }

  log_msg("  Querying NHDPlus HR waterbody/river polygons (EPSG:5070) ...")
  bbox_str <- paste(bbox["xmin"], bbox["ymin"], bbox["xmax"], bbox["ymax"],
                    sep = ",")

  result$waterbodies <- tryCatch(
    .fetch_nhd_polygon_layer(bbox_str, .nhd_waterbody_layer_id, "NHDWaterbody"),
    error = function(e) {
      log_msg("  WARNING: NHDWaterbody fetch failed: ", e$message)
      NULL
    })

  result$rivers <- tryCatch(
    .fetch_nhd_polygon_layer(bbox_str, .nhd_area_layer_id, "NHDArea"),
    error = function(e) {
      log_msg("  WARNING: NHDArea fetch failed: ", e$message)
      NULL
    })

  n_wb  <- if (is.null(result$waterbodies)) 0 else nrow(result$waterbodies)
  n_riv <- if (is.null(result$rivers))      0 else nrow(result$rivers)
  log_msg("  NHDPlus HR polygons: ", n_wb, " waterbody, ", n_riv, " river.")

  if (n_wb == 0 && n_riv == 0) {
    result$error <- "No NHDPlus HR waterbody or river polygons found in AOI"
  }
  result
}

# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------

#' Classify NHDWaterbody polygons into lake / pond / wetland groups
#'
#' @param wb sf object of NHDWaterbody polygons (lowercase field names) or NULL
#' @return list(lake = sf|NULL, pond = sf|NULL, wetland = sf|NULL)
.classify_waterbodies <- function(wb) {
  empty <- list(lake = NULL, pond = NULL, wetland = NULL)
  if (is.null(wb) || nrow(wb) == 0) return(empty)

  ftype <- suppressWarnings(as.integer(wb[["ftype"]]))

  # Total feature area in ha for the lake/pond split. Prefer the areasqkm
  # attribute; fall back to computed geometry area where missing.
  area_ha <- suppressWarnings(as.numeric(wb[["areasqkm"]])) * 100
  if (is.null(area_ha) || all(is.na(area_ha))) {
    area_ha <- as.numeric(st_area(st_transform(wb, 5070))) / 10000
  } else {
    need <- is.na(area_ha)
    if (any(need)) {
      geom_ha <- as.numeric(st_area(st_transform(wb[need, ], 5070))) / 10000
      area_ha[need] <- geom_ha
    }
  }

  is_wetland   <- !is.na(ftype) & ftype == .ftype_swampmarsh
  is_reservoir <- !is.na(ftype) & ftype == .ftype_reservoir
  is_lakepond  <- !is.na(ftype) & ftype == .ftype_lakepond

  is_lake <- is_reservoir |
             (is_lakepond & !is.na(area_ha) & area_ha >= .lake_pond_threshold_ha)
  is_pond <- is_lakepond & (is.na(area_ha) | area_ha < .lake_pond_threshold_ha)

  sub <- function(mask) if (any(mask)) wb[mask, ] else NULL
  list(lake = sub(is_lake), pond = sub(is_pond), wetland = sub(is_wetland))
}

#' Sum clipped polygon area (ha) per uid within a buffer layer
#'
#' @param polys sf polygons (EPSG:5070) or NULL
#' @param buf_proj sf buffer polygons (EPSG:5070) with a `uid` column
#' @return named numeric vector keyed by uid (0 for uids with no overlap)
.area_ha_by_uid <- function(polys, buf_proj) {
  uids <- buf_proj$uid
  out  <- setNames(rep(0, length(uids)), uids)
  if (is.null(polys) || nrow(polys) == 0) return(out)

  polys <- tryCatch(st_make_valid(polys), error = function(e) polys)
  inter <- tryCatch(
    suppressWarnings(st_intersection(polys, buf_proj[, "uid"])),
    error = function(e) {
      log_msg("    WARNING: area intersection failed: ", e$message)
      NULL
    })
  if (is.null(inter) || nrow(inter) == 0) return(out)

  gtypes <- unique(st_geometry_type(inter))
  if (any(gtypes %in% "GEOMETRYCOLLECTION")) {
    inter <- tryCatch(st_collection_extract(inter, "POLYGON"),
                      error = function(e) inter)
  }
  if (nrow(inter) == 0) return(out)

  inter$area_ha <- as.numeric(st_area(inter)) / 10000
  agg <- inter %>%
    st_drop_geometry() %>%
    group_by(uid) %>%
    summarise(area_ha = sum(area_ha, na.rm = TRUE), .groups = "drop")

  out[as.character(agg$uid)] <- agg$area_ha
  out
}

#' Sum clipped line length (meters) per uid within a buffer layer
#'
#' @param lines sf flowlines (any CRS) or NULL
#' @param buf_proj sf buffer polygons (EPSG:5070) with a `uid` column
#' @return named numeric vector keyed by uid (0 for uids with no overlap)
.length_m_by_uid <- function(lines, buf_proj) {
  uids <- buf_proj$uid
  out  <- setNames(rep(0, length(uids)), uids)
  if (is.null(lines) || nrow(lines) == 0) return(out)

  lines <- tryCatch(st_make_valid(st_transform(lines, 5070)),
                    error = function(e) NULL)
  if (is.null(lines)) return(out)

  inter <- tryCatch(
    suppressWarnings(st_intersection(lines, buf_proj[, "uid"])),
    error = function(e) {
      log_msg("    WARNING: stream intersection failed: ", e$message)
      NULL
    })
  if (is.null(inter) || nrow(inter) == 0) return(out)

  gtypes <- unique(st_geometry_type(inter))
  if (any(gtypes %in% "GEOMETRYCOLLECTION")) {
    inter <- tryCatch(st_collection_extract(inter, "LINESTRING"),
                      error = function(e) inter)
  }
  if (nrow(inter) == 0) return(out)

  inter$len_m <- as.numeric(st_length(inter))
  agg <- inter %>%
    st_drop_geometry() %>%
    group_by(uid) %>%
    summarise(len_m = sum(len_m, na.rm = TRUE), .groups = "drop")

  out[as.character(agg$uid)] <- agg$len_m
  out
}

# ---------------------------------------------------------------------------
# Extraction (per-buffer, long)
# ---------------------------------------------------------------------------

#' Extract per-buffer hydro-area covariates across all buffer scales
#'
#' For every buffer scale, computes within-buffer surface areas (ha) of lakes,
#' ponds and wetlands (from NHDWaterbody), clipped flowline length (m, from
#' NHDPlus HR flowlines), plus composite metrics:
#'   stillw = wetland + pond + lake
#'   water  = stillw + river-polygon area (NHDArea StreamRiver 460)
#'
#' @param buffers Named list of cumulative-disk sf (EPSG:5070), each with `uid`
#' @param waterbodies sf NHDWaterbody polygons or NULL (from fetch_waterbody_features)
#' @param rivers sf NHDArea polygons or NULL (from fetch_waterbody_features)
#' @param flowlines sf NHDPlus HR flowlines or NULL (from fetch_hydro_features)
#' @return LONG data.frame(uid, buffer_scale, lake, pond, wetland, streams,
#'         stillw, water). Every uid present at every scale (0 where absent).
#' @export
extract_hydro_area_covariates <- function(buffers, waterbodies, rivers, flowlines) {
  log_msg("Extracting hydro-area covariates across ", length(buffers),
          " buffer scale(s) ...")

  wb_class <- tryCatch(.classify_waterbodies(waterbodies), error = function(e) {
    log_msg("  WARNING: waterbody classification failed: ", e$message)
    list(lake = NULL, pond = NULL, wetland = NULL)
  })

  # River polygons: keep only StreamRiver (FType 460) = "large" rivers.
  river_polys <- NULL
  if (!is.null(rivers) && nrow(rivers) > 0) {
    rf <- suppressWarnings(as.integer(rivers[["ftype"]]))
    keep <- !is.na(rf) & rf == .ftype_streamriver
    if (any(keep)) river_polys <- rivers[keep, ]
  }

  results_list <- list()
  scale_names  <- names(buffers)
  n_scales     <- length(buffers)

  for (idx in seq_along(scale_names)) {
    scale <- scale_names[idx]
    buf   <- buffers[[scale]]
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m (",
            nrow(buf), " feature(s)) ...")

    buf_proj <- tryCatch(st_make_valid(st_transform(buf, 5070) %>% select(uid)),
                         error = function(e) {
                           log_msg("    WARNING: buffer prep failed: ", e$message)
                           NULL
                         })
    if (is.null(buf_proj)) {
      # Emit zero rows for every uid at this scale so the frame stays complete.
      results_list[[scale]] <- data.frame(
        uid = buf$uid, buffer_scale = as.numeric(scale),
        lake = 0, pond = 0, wetland = 0, streams = 0,
        stillw = 0, water = 0, stringsAsFactors = FALSE)
      next
    }

    lake_ha    <- .area_ha_by_uid(wb_class$lake,    buf_proj)
    pond_ha    <- .area_ha_by_uid(wb_class$pond,    buf_proj)
    wetland_ha <- .area_ha_by_uid(wb_class$wetland, buf_proj)
    river_ha   <- .area_ha_by_uid(river_polys,      buf_proj)
    streams_m  <- .length_m_by_uid(flowlines,       buf_proj)

    uids   <- buf_proj$uid
    stillw <- wetland_ha[uids] + pond_ha[uids] + lake_ha[uids]
    water  <- stillw + river_ha[uids]

    results_list[[scale]] <- data.frame(
      uid          = uids,
      buffer_scale = as.numeric(scale),
      lake         = as.numeric(lake_ha[uids]),
      pond         = as.numeric(pond_ha[uids]),
      wetland      = as.numeric(wetland_ha[uids]),
      streams      = as.numeric(streams_m[uids]),
      stillw       = as.numeric(stillw),
      water        = as.numeric(water),
      stringsAsFactors = FALSE
    )
    log_msg("  [", idx, "/", n_scales, "] Buffer ", scale, " m — done.")
  }

  out <- bind_rows(results_list)
  log_msg("Hydro-area extraction complete — ", nrow(out), " rows.")
  out
}

# ---------------------------------------------------------------------------
# River12 scalar
# ---------------------------------------------------------------------------

#' Surface area (ha) of large rivers within 12 km of each facility centroid
#'
#' Buffers each feature's centroid by 12 km and sums the intersected area of
#' NHDArea StreamRiver (FType 460) polygons. Corresponds to CSV `River12_ha`.
#'
#' @param features sf object of the original (un-buffered) facility polygons,
#'        with a `uid` column
#' @param rivers sf NHDArea polygons or NULL (from fetch_waterbody_features)
#' @return data.frame(uid, River) — one row per uid (0 where none / on error)
#' @export
extract_river12 <- function(features, rivers) {
  log_msg("Extracting River (large rivers within 12 km of centroid) ...")

  uids <- tryCatch(features$uid, error = function(e) NULL)
  if (is.null(uids)) {
    log_msg("  WARNING: features has no uid column.")
    return(data.frame(uid = character(0), River = numeric(0)))
  }

  base <- data.frame(uid = uids, River = 0, stringsAsFactors = FALSE)

  if (is.null(rivers) || nrow(rivers) == 0) {
    log_msg("  No river polygons supplied — River = 0 for all uids.")
    return(base)
  }

  # Restrict to large rivers (StreamRiver 460)
  rf   <- suppressWarnings(as.integer(rivers[["ftype"]]))
  keep <- !is.na(rf) & rf == .ftype_streamriver
  if (!any(keep)) {
    log_msg("  No StreamRiver (FType 460) polygons — River = 0 for all uids.")
    return(base)
  }
  river_polys <- st_make_valid(rivers[keep, ])

  disks <- tryCatch({
    feats_proj <- st_make_valid(st_transform(features, 5070))
    cent <- suppressWarnings(st_centroid(st_geometry(feats_proj)))
    d <- st_sf(uid = uids, geometry = st_buffer(cent, dist = 12000), crs = 5070)
    st_make_valid(d)
  }, error = function(e) {
    log_msg("  WARNING: centroid/buffer construction failed: ", e$message)
    NULL
  })
  if (is.null(disks)) return(base)

  river_polys <- st_transform(river_polys, 5070)
  area_vec <- .area_ha_by_uid(river_polys, disks)  # keyed by uid, 0 default

  base$River <- as.numeric(area_vec[base$uid])
  base$River[is.na(base$River)] <- 0
  log_msg("  River extraction complete — ", nrow(base), " uid(s).")
  base
}
