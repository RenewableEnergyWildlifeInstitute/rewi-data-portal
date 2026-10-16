# ---------------------------------------------------------------------------
# r-batch jobs: covariate refresh and simulation model fit (architecture 10.6)
# ---------------------------------------------------------------------------
#
# apps/jobs/covariates_refresh.R and apps/jobs/fit_sim_model.R are thin
# command-line wrappers around job_covariates_refresh() and
# job_fit_sim_model(). The logic lives in the package so it is unit-tested
# with the database replaced by in-memory fakes (tests/testthat/test-jobs.R).
#
# Both jobs connect as wh_trainer, which may SELECT mart.sim_training_set and
# covariates.*, and INSERT/UPDATE (never DELETE) sim.* and covariates.*. So
# both are append-only: covariates are inserted only for sites that have none,
# and each fit inserts a new sim.model_run. Neither job can see a fact table
# or a facility geometry, which is why facility landscapes are built from the
# deployment points the mart exposes (see sim_training_sites()).
#
# Every database touch goes through the small wh_*() functions below, which
# the tests mock.
#
# How training rows find their covariates (covariates.site_covariate keys):
#
#   facility deployment  facility_id    landscape around the facility footprint
#                                       (centre of its deployments, buffered to
#                                       total_area_ha), shared by all of them
#   control deployment   deployment_pk  landscape around the camera point,
#                                       buffered to control_footprint_ha
#   archetype            archetype      apps/jobs/archetypes.csv, for the app

SITE_COVARIATE_TABLE <- c(schema = "covariates", table = "site_covariate")
CACHE_INDEX_TABLE <- c(schema = "covariates", table = "cache_index")

# ---------------------------------------------------------------------------
# Database access (mocked in tests)
# ---------------------------------------------------------------------------

#' Run a query and return a data.frame
#' @noRd
wh_query <- function(con, sql, params = NULL) {
  if (is.null(params)) DBI::dbGetQuery(con, sql) else
    DBI::dbGetQuery(con, sql, params = params)
}

#' Column names of a warehouse table (empty when it does not exist)
#'
#' The jobs write only columns the table has. covariates.* is owned by the
#' warehouse migrations, and introspecting it keeps an extra or not-yet-added
#' optional column (archetype, geom_hash, computed_at) from failing the job.
#' @noRd
wh_table_columns <- function(con, schema, table) {
  wh_query(con, "
    SELECT column_name FROM information_schema.columns
     WHERE table_schema = $1 AND table_name = $2
     ORDER BY ordinal_position", params = list(schema, table))$column_name
}

#' Append rows, keeping only the columns the table has
#' @return number of rows written
#' @noRd
wh_insert <- function(con, schema, table, df, columns = NULL) {
  if (is.null(df) || nrow(df) == 0) return(0L)
  if (is.null(columns)) columns <- wh_table_columns(con, schema, table)
  df <- as.data.frame(df)[, intersect(names(df), columns), drop = FALSE]
  DBI::dbAppendTable(con, DBI::Id(schema = schema, table = table), df)
  nrow(df)
}

#' Take a session-level advisory lock so two runs of a job never overlap
#'
#' A nightly run that overruns into the next one (or a manual run during a
#' scheduled one) would otherwise insert the same sites twice.
#' @noRd
wh_try_lock <- function(con, name) {
  isTRUE(wh_query(con, "SELECT pg_try_advisory_lock(hashtext($1)) AS ok",
                  params = list(name))$ok[1])
}

#' Run `code` in a transaction (rolled back on error)
#' @noRd
wh_transaction <- function(con, code) {
  DBI::dbWithTransaction(con, code)
}

#' Deployments and facilities of the training set (one row per deployment)
#' @noRd
wh_read_training_sites <- function(con) {
  wh_query(con, "
    SELECT DISTINCT deployment_pk, facility_id::text AS facility_id,
           technology, total_area_ha, lon, lat
      FROM mart.sim_training_set")
}

#' The whole training set (one row per deployment x species)
#' @noRd
wh_read_training <- function(con) {
  wh_query(con, "SELECT * FROM mart.sim_training_set")
}

#' Key columns of every stored site_covariate row
#' @noRd
wh_read_covariate_keys <- function(con, key_cols) {
  if (length(key_cols) == 0) return(data.frame())
  sel <- paste(sprintf("%s::text AS %s", key_cols, key_cols), collapse = ", ")
  wh_query(con, sprintf("SELECT DISTINCT %s FROM covariates.site_covariate",
                        sel))
}

#' Stored covariate values for the given key columns (newest first)
#' @noRd
wh_read_covariates <- function(con, key_cols, has_computed_at) {
  sel <- paste(sprintf("%s::text AS %s", key_cols, key_cols), collapse = ", ")
  where <- paste(sprintf("%s IS NOT NULL", key_cols), collapse = " OR ")
  order <- if (has_computed_at) " ORDER BY computed_at DESC" else ""
  wh_query(con, sprintf(
    "SELECT %s, covariate, value FROM covariates.site_covariate WHERE %s%s",
    sel, where, order))
}

#' Geometry hashes already in covariates.cache_index
#' @noRd
wh_read_cache_hashes <- function(con, hash_col) {
  wh_query(con, sprintf("SELECT DISTINCT %s::text AS h FROM covariates.cache_index",
                        hash_col))$h
}

#' Insert one sim.model_run row and return its run_id (as text)
#' @noRd
wh_insert_model_run <- function(con, run) {
  wh_query(con, "
    INSERT INTO sim.model_run
      (fitted_at, n_studies, n_owners, n_deployments, training_hash, metrics,
       artifact_path)
    VALUES ($1::timestamptz, $2, $3, $4, $5, $6::jsonb, $7)
    RETURNING run_id::text AS run_id",
    params = list(run$fitted_at, as.integer(run$n_studies),
                  as.integer(run$n_owners), as.integer(run$n_deployments),
                  run$training_hash, run$metrics, run$artifact_path))$run_id[1]
}

# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------

#' The landscapes the model is trained on, one row per site
#'
#' Facility deployments share their facility's landscape: a footprint of the
#' facility's `total_area_ha` centred on the mean of its deployment points
#' (wh_trainer cannot read core.facility geometries; this is the same
#' "point buffered to the stated area" the app uses for a clicked site).
#' Control deployments use their own point buffered to `control_footprint_ha`,
#' as does a facility with no stated area. A camera point cannot be used bare:
#' footprint means (elevation, ruggedness) need at least a few 10 m DEM cells,
#' and a comparable footprint makes "no facility" compare like with like.
#'
#' @param sites data.frame(deployment_pk, facility_id, technology,
#'   total_area_ha, lon, lat), one row per deployment
#' @param control_footprint_ha footprint for controls (default 40 ha, the
#'   app's default facility footprint; REWI_SIM_CONTROL_FOOTPRINT_HA in the job)
#' @return sf (EPSG:4326) with uid ("facility:<id>" / "deployment:<pk>"),
#'   role, facility_id, deployment_pk, footprint_ha
#' @export
sim_training_sites <- function(sites, control_footprint_ha = 40) {
  sites <- as.data.frame(sites)
  sites$deployment_pk <- .as_key(sites$deployment_pk)
  sites$facility_id <- as.character(sites$facility_id)
  sites <- sites[!is.na(sites$lon) & !is.na(sites$lat), , drop = FALSE]
  role <- sim_site_role(sites$facility_id, sites$technology)
  sites$role <- role
  sites <- sites[!is.na(role), , drop = FALSE]
  if (nrow(sites) == 0) return(.empty_site_sf())

  fac <- sites[sites$role == "facility", , drop = FALSE]
  ctl <- sites[sites$role == "control", , drop = FALSE]
  ctl <- ctl[!duplicated(ctl$deployment_pk), , drop = FALSE]

  fac_rows <- lapply(split(fac, fac$facility_id), function(d) {
    pts <- sf::st_transform(
      sf::st_as_sf(d, coords = c("lon", "lat"), crs = 4326), 5070)
    centre <- sf::st_transform(
      sf::st_centroid(sf::st_union(sf::st_geometry(pts))), 4326)
    area <- stats::median(as.numeric(d$total_area_ha), na.rm = TRUE)
    sf::st_sf(uid = paste0("facility:", d$facility_id[1]), role = "facility",
              facility_id = as.character(d$facility_id[1]),
              deployment_pk = NA_character_,
              footprint_ha = if (is.finite(area) && area > 0) area else
                control_footprint_ha,
              geometry = centre)
  })
  ctl_sf <- if (nrow(ctl)) {
    sf::st_sf(uid = paste0("deployment:", ctl$deployment_pk), role = "control",
              facility_id = NA_character_,
              deployment_pk = as.character(ctl$deployment_pk),
              footprint_ha = control_footprint_ha,
              geometry = sf::st_sfc(lapply(seq_len(nrow(ctl)), function(i) {
                sf::st_point(c(ctl$lon[i], ctl$lat[i]))
              }), crs = 4326))
  } else NULL
  out <- do.call(rbind, c(fac_rows, list(ctl_sf)))
  if (is.null(out)) return(.empty_site_sf())
  rownames(out) <- NULL
  out
}

#' @noRd
.empty_site_sf <- function() {
  sf::st_sf(uid = character(0), role = character(0), facility_id = character(0),
            deployment_pk = character(0), footprint_ha = numeric(0),
            geometry = sf::st_sfc(crs = 4326))
}

#' Landscape archetypes from a CSV (archetype, lon, lat, footprint_ha)
#'
#' Archetypes are representative landscapes the app offers when a user does
#' not want to wait for their own site's covariates.
#'
#' @param path CSV path
#' @return sf (EPSG:4326) shaped like [sim_training_sites()] plus `archetype`
#' @export
sim_archetype_sites <- function(path) {
  a <- utils::read.csv(path, stringsAsFactors = FALSE, comment.char = "#",
                       strip.white = TRUE)
  need <- c("archetype", "lon", "lat", "footprint_ha")
  if (!all(need %in% names(a))) {
    stop("archetype file needs columns: ", paste(need, collapse = ", "))
  }
  a <- a[nzchar(a$archetype), , drop = FALSE]
  if (anyDuplicated(a$archetype)) stop("archetype names must be unique")
  if (nrow(a) == 0) return(.empty_site_sf())
  sf::st_sf(uid = paste0("archetype:", a$archetype), role = "archetype",
            facility_id = NA_character_, deployment_pk = NA_character_,
            footprint_ha = as.numeric(a$footprint_ha),
            archetype = a$archetype,
            geometry = sf::st_sfc(lapply(seq_len(nrow(a)), function(i) {
              sf::st_point(c(a$lon[i], a$lat[i]))
            }), crs = 4326))
}

#' Which key column identifies each kind of site in site_covariate
#' @noRd
.site_key_column <- c(facility = "facility_id", control = "deployment_pk",
                      archetype = "archetype")

#' uid of stored rows, rebuilt from their key columns
#' @noRd
.stored_uids <- function(keys) {
  if (is.null(keys) || nrow(keys) == 0) return(character(0))
  uid <- rep(NA_character_, nrow(keys))
  for (role in names(.site_key_column)) {
    col <- .site_key_column[[role]]
    if (!col %in% names(keys)) next
    prefix <- c(facility = "facility:", control = "deployment:",
                archetype = "archetype:")[[role]]
    v <- keys[[col]]
    set <- is.na(uid) & !is.na(v)
    uid[set] <- paste0(prefix, v[set])
  }
  unique(uid[!is.na(uid)])
}

#' Long site_covariate rows for computed sites
#'
#' @param wide site_covariates() output whose `uid` matches `sites$uid`
#' @param sites sf from sim_training_sites() / sim_archetype_sites()
#' @param nlcd_year land-cover year
#' @param computed_at timestamp recorded on every row
#' @return data.frame with facility_id, deployment_pk, archetype, geom_hash,
#'   buffer_m, covariate, value, source, source_year, computed_at; NA values
#'   are not stored
#' @export
site_covariate_rows <- function(wide, sites, nlcd_year,
                                computed_at = Sys.time()) {
  long <- site_covariates_long(wide, nlcd_year)
  long <- long[!is.na(long$value), , drop = FALSE]
  if (nrow(long) == 0) return(data.frame())
  meta <- sf::st_drop_geometry(sites)
  if (!"archetype" %in% names(meta)) meta$archetype <- NA_character_
  hashes <- attr(wide, "geom_hash")
  meta$geom_hash <- if (!is.null(hashes)) hashes[match(meta$uid, wide$uid)] else
    NA_character_
  meta <- meta[, c("uid", "facility_id", "deployment_pk", "archetype",
                   "geom_hash")]
  out <- merge(long, meta, by = "uid", all.x = TRUE, sort = FALSE)
  out$computed_at <- computed_at
  out <- out[order(out$uid, out$covariate), , drop = FALSE]
  rownames(out) <- NULL
  out[, c("facility_id", "deployment_pk", "archetype", "geom_hash", "buffer_m",
          "covariate", "value", "source", "source_year", "computed_at")]
}

#' covariates.cache_index rows, named after the table's own columns
#'
#' The index records where each site's cached covariate row lives on the
#' shared r_cache volume, per scale. The column spellings are looked up
#' (geom_hash or geometry_hash, scale or buffer_m, year or source_year...)
#' because the table is defined by the warehouse migrations.
#'
#' @return data.frame or NULL when the table lacks a hash or path column
#' @noRd
.cache_index_rows <- function(hashes, scales, nlcd_year, cache_dir, columns) {
  pick <- function(cands) {
    hit <- intersect(cands, columns)
    if (length(hit)) hit[1] else NA_character_
  }
  hash_col <- pick(c("geom_hash", "geometry_hash", "hash"))
  path_col <- pick(c("path", "cache_path", "file_path"))
  if (is.na(hash_col) || is.na(path_col) || length(hashes) == 0) return(NULL)
  grid <- expand.grid(h = hashes, s = as.integer(scales),
                      stringsAsFactors = FALSE)
  out <- data.frame(grid$h, stringsAsFactors = FALSE)
  names(out) <- hash_col
  out[[path_col]] <- file.path(cache_dir, paste0(grid$h, ".rds"))
  for (spec in list(list(c("scale", "scale_m", "buffer_m"), grid$s),
                    list("dataset", "site_covariates"),
                    list(c("year", "source_year", "nlcd_year"),
                         as.integer(nlcd_year)))) {
    col <- pick(spec[[1]])
    if (!is.na(col)) out[[col]] <- spec[[2]]
  }
  out
}

# ---------------------------------------------------------------------------
# Job: covariates_refresh
# ---------------------------------------------------------------------------

#' Compute and store covariates for training sites that have none
#'
#' Finds solar facilities and control deployments in mart.sim_training_set
#' (and the archetypes listed in `archetypes_path`) without
#' covariates.site_covariate rows, computes them with
#' [site_covariates_cached()] in chunks, and inserts each chunk in its own
#' transaction, so a crash loses at most one chunk and the next night resumes
#' (the per-site disk cache keeps what was already downloaded). Sites whose
#' land cover or elevation could not be fetched are skipped and retried on the
#' next run.
#'
#' @param con DBI connection as wh_trainer
#' @param nlcd_year NLCD year (REWI_SIM_NLCD_YEAR; the app must use the same)
#' @param scales buffer distances in metres
#' @param archetypes_path CSV of archetypes, or NULL/"" to skip
#' @param chunk_size sites per site_covariates() call
#' @param max_sites stop after this many sites (for a first, partial run)
#' @param control_footprint_ha see [sim_training_sites()]
#' @param cache_dir rewicov per-site cache directory
#' @param compute_fun replaceable in tests
#' @return list(status, n_candidates, n_written, n_degraded, n_failed_chunks)
#' @export
job_covariates_refresh <- function(con, nlcd_year = 2021L,
                                   scales = c(400, 1600, 3000, 12000),
                                   archetypes_path = NULL, chunk_size = 25L,
                                   max_sites = Inf, control_footprint_ha = 40,
                                   cache_dir = rewicov_cache_dir("site_covariates"),
                                   compute_fun = site_covariates_cached) {
  if (!wh_try_lock(con, "rewi:covariates_refresh")) {
    log_msg("Another covariates_refresh run holds the lock; exiting.")
    return(list(status = "locked"))
  }
  columns <- wh_table_columns(con, SITE_COVARIATE_TABLE[["schema"]],
                              SITE_COVARIATE_TABLE[["table"]])
  required <- c("covariate", "value", "buffer_m")
  if (!all(required %in% columns)) {
    stop("covariates.site_covariate is missing column(s): ",
         paste(setdiff(required, columns), collapse = ", "))
  }
  key_cols <- intersect(unname(.site_key_column), columns)

  sites <- sim_training_sites(wh_read_training_sites(con), control_footprint_ha)
  if (!is.null(archetypes_path) && nzchar(archetypes_path)) {
    arche <- sim_archetype_sites(archetypes_path)
    sites$archetype <- rep(NA_character_, nrow(sites))
    sites <- rbind(sites, arche)
  }
  roles_storable <- names(.site_key_column)[.site_key_column %in% key_cols]
  unstorable <- !sites$role %in% roles_storable
  if (any(unstorable)) {
    log_msg("WARNING: covariates.site_covariate has no ",
            paste(unique(.site_key_column[sites$role[unstorable]]), collapse = "/"),
            " column; skipping ", sum(unstorable), " site(s) of role(s) ",
            paste(unique(sites$role[unstorable]), collapse = ", "), ".")
    sites <- sites[!unstorable, , drop = FALSE]
  }

  done <- .stored_uids(wh_read_covariate_keys(con, key_cols))
  todo <- sites[!sites$uid %in% done, , drop = FALSE]
  log_msg("covariates_refresh: ", nrow(sites), " site(s) in the training set",
          " and archetypes, ", nrow(todo), " without covariates.")
  if (is.finite(max_sites) && nrow(todo) > max_sites) {
    todo <- todo[seq_len(max_sites), , drop = FALSE]
    log_msg("  limited to the first ", max_sites, " site(s) this run.")
  }

  idx_cols <- tryCatch(wh_table_columns(con, CACHE_INDEX_TABLE[["schema"]],
                                        CACHE_INDEX_TABLE[["table"]]),
                       error = function(e) character(0))
  written <- 0L
  degraded <- 0L
  failed <- 0L
  chunks <- split(seq_len(nrow(todo)),
                  ceiling(seq_len(nrow(todo)) / max(1L, as.integer(chunk_size))))
  for (k in seq_along(chunks)) {
    part <- todo[chunks[[k]], , drop = FALSE]
    log_msg("--- chunk ", k, "/", length(chunks), ": ", nrow(part), " site(s) ---")
    res <- tryCatch({
      wide <- compute_fun(part[, "uid"], footprint_ha = part$footprint_ha,
                          scales = scales, nlcd_year = nlcd_year,
                          cache_dir = cache_dir)
      ok <- site_covariates_complete(wide)
      keep <- wide[ok, , drop = FALSE]
      attr(keep, "geom_hash") <- attr(wide, "geom_hash")[ok]
      rows <- site_covariate_rows(keep, part, nlcd_year)
      n <- 0L
      if (nrow(rows)) {
        wh_transaction(con, {
          n <- wh_insert(con, SITE_COVARIATE_TABLE[["schema"]],
                         SITE_COVARIATE_TABLE[["table"]], rows, columns)
        })
      }
      .record_cache_index(con, attr(keep, "geom_hash"), scales, nlcd_year,
                          cache_dir, idx_cols)
      list(n_sites = sum(ok), n_degraded = sum(!ok), n_rows = n)
    }, error = function(e) {
      log_msg("  ERROR in chunk ", k, ": ", conditionMessage(e))
      NULL
    })
    if (is.null(res)) {
      failed <- failed + 1L
      next
    }
    written <- written + res$n_sites
    degraded <- degraded + res$n_degraded
    log_msg("  stored ", res$n_sites, " site(s) (", res$n_rows, " rows); ",
            res$n_degraded, " incomplete, retried next run.")
  }
  status <- if (failed > 0) "partial" else "ok"
  log_msg("covariates_refresh ", status, ": ", written, " site(s) stored, ",
          degraded, " incomplete, ", failed, " failed chunk(s).")
  list(status = status, n_candidates = nrow(todo), n_written = written,
       n_degraded = degraded, n_failed_chunks = failed)
}

#' Insert cache_index rows for newly stored hashes (best effort)
#'
#' The index only describes the disk cache; failing to write it never fails
#' the job, so it runs in its own transaction after the covariates commit.
#' @noRd
.record_cache_index <- function(con, hashes, scales, nlcd_year, cache_dir,
                                idx_cols) {
  hashes <- unique(hashes[!is.na(hashes)])
  if (length(idx_cols) == 0 || length(hashes) == 0) return(invisible(0L))
  rows <- .cache_index_rows(hashes, scales, nlcd_year, cache_dir, idx_cols)
  if (is.null(rows)) return(invisible(0L))
  tryCatch({
    known <- wh_read_cache_hashes(con, names(rows)[1])
    rows <- rows[!rows[[1]] %in% known, , drop = FALSE]
    if (nrow(rows)) {
      wh_transaction(con, wh_insert(con, CACHE_INDEX_TABLE[["schema"]],
                                    CACHE_INDEX_TABLE[["table"]], rows, idx_cols))
    }
    invisible(nrow(rows))
  }, error = function(e) {
    log_msg("  cache_index not updated (non-fatal): ", conditionMessage(e))
    invisible(0L)
  })
}

# ---------------------------------------------------------------------------
# Job: fit_sim_model
# ---------------------------------------------------------------------------

#' Join stored covariates to training deployments
#'
#' Facility deployments take their facility's covariates and controls their
#' own (see [sim_training_sites()]). Where a covariate was stored more than
#' once, the first row wins, which is the newest when `long` is ordered by
#' computed_at descending.
#'
#' @param training mart.sim_training_set rows
#' @param long data.frame(facility_id, deployment_pk, covariate, value)
#' @return data.frame(deployment_pk, <covariate columns>)
#' @export
sim_training_covariates <- function(training, long) {
  deps <- as.data.frame(training)
  deps <- deps[!duplicated(deps$deployment_pk), , drop = FALSE]
  deps$deployment_pk <- .as_key(deps$deployment_pk)
  role <- sim_site_role(deps$facility_id, deps$technology)
  deps$uid <- ifelse(role %in% "facility", paste0("facility:", deps$facility_id),
                     paste0("deployment:", deps$deployment_pk))
  if (is.null(long) || nrow(long) == 0) {
    return(data.frame(deployment_pk = deps$deployment_pk))
  }
  long <- as.data.frame(long)
  for (col in c("facility_id", "deployment_pk")) {
    if (!col %in% names(long)) long[[col]] <- NA_character_
  }
  long$uid <- ifelse(!is.na(long$facility_id), paste0("facility:", long$facility_id),
                     ifelse(!is.na(long$deployment_pk),
                            paste0("deployment:", long$deployment_pk), NA))
  long <- long[!is.na(long$uid), c("uid", "covariate", "value")]
  wide <- site_covariates_wide(long, id_col = "uid")
  out <- merge(deps[, c("deployment_pk", "uid")], wide, by = "uid", all.x = TRUE)
  out$uid <- NULL
  out
}

#' Where a fit's artifact is saved: <models_dir>/solar_camtrap/<date>.rds
#'
#' A second fit on the same day gets a time suffix rather than overwriting
#' the file an earlier sim.model_run row points to.
#' @export
sim_artifact_path <- function(models_dir, when = Sys.time()) {
  dir <- file.path(models_dir, "solar_camtrap")
  base <- format(when, "%Y-%m-%d", tz = "UTC")
  path <- file.path(dir, paste0(base, ".rds"))
  if (file.exists(path)) {
    path <- file.path(dir, paste0(base, "-", format(when, "%H%M%S", tz = "UTC"),
                                  ".rds"))
  }
  path
}

#' Summary metrics for sim.model_run.metrics (JSON text)
#' @export
sim_run_metrics <- function(artifact) {
  sp <- artifact$species
  aic <- vapply(artifact$fits, function(f) {
    if (is.null(f$aic)) NA_real_ else as.numeric(f$aic)
  }, numeric(1))
  jsonlite::toJSON(list(
    artifact_version = artifact$artifact_version,
    family = artifact$family,
    thresholds = as.list(artifact$thresholds),
    n_species = nrow(sp),
    n_released = sum(sp$released %in% TRUE),
    fit_status = as.list(table(sp$fit_status)),
    n_facilities = artifact$training$n_facilities,
    n_control_deployments = artifact$training$n_control_deployments,
    dropped_incomplete = artifact$training$dropped_incomplete,
    extrapolation_threshold = artifact$extrapolation$threshold,
    landscape_terms = vapply(artifact$design$landscape_terms, `[[`, "", "name"),
    aic = as.list(aic[is.finite(aic)]),
    versions = as.list(artifact$versions)),
    auto_unbox = TRUE, na = "null", digits = NA, null = "null")
}

#' Fit the simulation model and record the run
#'
#' Reads mart.sim_training_set and the training sites' covariates, fits the
#' per-species GLMMs ([sim_build_artifact()]), saves the artifact RDS under
#' `models_dir`, and inserts sim.model_run plus one sim.model_species row per
#' species in one transaction. If the database write fails the RDS is removed,
#' so the volume never holds an artifact no run points to.
#'
#' @param con DBI connection as wh_trainer
#' @param models_dir models volume (REWI_MODELS_DIR, default /models)
#' @param min_studies,min_owners release thresholds (REWI_MIN_STUDIES /
#'   REWI_MIN_OWNERS, matching rewi.insights.min_*)
#' @param dry_run fit but write nothing
#' @param fit_fun replaceable in tests
#' @param now time of the run
#' @return list(status, run_id, artifact_path, n_species, n_released)
#' @export
job_fit_sim_model <- function(con, models_dir = "/models",
                              min_studies = sim_thresholds()[["min_studies"]],
                              min_owners = sim_thresholds()[["min_owners"]],
                              dry_run = FALSE, fit_fun = sim_fit_species,
                              now = Sys.time()) {
  if (!wh_try_lock(con, "rewi:fit_sim_model")) {
    log_msg("Another fit_sim_model run holds the lock; exiting.")
    return(list(status = "locked"))
  }
  training <- wh_read_training(con)
  if (nrow(training) == 0) {
    log_msg("mart.sim_training_set is empty; nothing to fit.")
    return(list(status = "no_data"))
  }
  columns <- wh_table_columns(con, SITE_COVARIATE_TABLE[["schema"]],
                              SITE_COVARIATE_TABLE[["table"]])
  key_cols <- intersect(c("facility_id", "deployment_pk"), columns)
  long <- if (length(key_cols)) {
    wh_read_covariates(con, key_cols, "computed_at" %in% columns)
  } else NULL
  covs <- sim_training_covariates(training, long)
  value_cols <- setdiff(names(covs), "deployment_pk")
  if (length(value_cols) == 0 ||
      !any(rowSums(!is.na(as.matrix(covs[, value_cols, drop = FALSE]))) > 0)) {
    # Fitting would silently drop every landscape term; refuse instead.
    stop("no training deployment has covariates in covariates.site_covariate; ",
         "run jobs/covariates_refresh.R first")
  }
  log_msg("Training set: ", nrow(training), " deployment x species row(s); ",
          sum(!is.na(long$value)), " stored covariate value(s).")

  art <- sim_build_artifact(training, covs, min_studies = min_studies,
                            min_owners = min_owners, fit_fun = fit_fun)
  art$fitted_at <- format(now, "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
  sp <- art$species
  log_msg("Fitted ", nrow(sp), " species; ", sum(sp$released %in% TRUE),
          " released (>= ", min_studies, " studies, >= ", min_owners, " owners).")
  if (dry_run) {
    log_msg("Dry run: nothing written.")
    return(list(status = "dry_run", run_id = NA_character_,
                artifact_path = NA_character_, n_species = nrow(sp),
                n_released = sum(sp$released %in% TRUE), artifact = art))
  }

  path <- sim_artifact_path(models_dir, now)
  dir.create(dirname(path), recursive = TRUE, showWarnings = FALSE)
  if (!.write_rds_atomic(art, path)) stop("could not write model artifact ", path)

  run_id <- tryCatch(wh_transaction(con, {
    id <- wh_insert_model_run(con, list(
      fitted_at = art$fitted_at, n_studies = art$training$n_studies,
      n_owners = art$training$n_owners, n_deployments = art$training$n_deployments,
      training_hash = art$training$training_hash,
      metrics = as.character(sim_run_metrics(art)), artifact_path = path))
    wh_insert(con, "sim", "model_species", data.frame(
      run_id = id, scientific_name = sp$scientific_name,
      taxon_id = sp$taxon_id, n_studies = as.integer(sp$n_studies),
      n_owners = as.integer(sp$n_owners), released = sp$released %in% TRUE,
      stringsAsFactors = FALSE),
      columns = c("run_id", "scientific_name", "taxon_id", "n_studies",
                  "n_owners", "released"))
    id
  }), error = function(e) {
    unlink(path)
    stop("recording the model run failed (artifact removed): ",
         conditionMessage(e), call. = FALSE)
  })
  log_msg("Recorded sim.model_run ", run_id, " -> ", path)
  list(status = "ok", run_id = run_id, artifact_path = path,
       n_species = nrow(sp), n_released = sum(sp$released %in% TRUE))
}
