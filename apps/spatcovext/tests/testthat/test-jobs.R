# The r-batch jobs (apps/jobs/*.R wrap job_covariates_refresh() and
# job_fit_sim_model()). The warehouse is replaced by an in-memory fake: every
# database touch in R/warehouse_jobs.R goes through a wh_*() function, and
# those are mocked here.

# A fake warehouse: tables as data.frames in an environment.
fake_warehouse <- function(training,
                           site_covariate_cols = c("site_covariate_id", "site_id",
                                                   "facility_id", "deployment_pk",
                                                   "archetype", "geom_hash",
                                                   "buffer_m", "covariate", "value",
                                                   "source", "source_year",
                                                   "computed_at"),
                           cache_index_cols = c("geom_hash", "scale", "dataset",
                                                "year", "path"),
                           fail_model_species = FALSE) {
  db <- new.env()
  db$training <- training
  db$cols <- list(site_covariate = site_covariate_cols,
                  cache_index = cache_index_cols,
                  model_species = c("run_id", "scientific_name", "taxon_id",
                                    "n_studies", "n_owners", "released"))
  db$tables <- list(site_covariate = data.frame(), cache_index = data.frame(),
                    model_species = data.frame(), model_run = list())
  db$locked <- character(0)
  db$transactions <- 0L
  db$fail_model_species <- fail_model_species
  db
}

local_fake_warehouse <- function(db, env = parent.frame()) {
  testthat::local_mocked_bindings(
    wh_try_lock = function(con, name) {
      if (name %in% db$locked) return(FALSE)
      db$locked <- c(db$locked, name)
      TRUE
    },
    wh_table_columns = function(con, schema, table) db$cols[[table]] %||% character(0),
    wh_read_training_sites = function(con) {
      t <- db$training
      t <- t[!duplicated(t$deployment_pk),
             c("deployment_pk", "facility_id", "technology", "total_area_ha",
               "lon", "lat")]
      t
    },
    wh_read_training = function(con) db$training,
    wh_read_covariate_keys = function(con, key_cols) {
      sc <- db$tables$site_covariate
      if (nrow(sc) == 0) return(data.frame())
      unique(sc[, key_cols, drop = FALSE])
    },
    wh_read_covariates = function(con, key_cols, has_computed_at) {
      sc <- db$tables$site_covariate
      if (nrow(sc) == 0) return(data.frame())
      sc[, c(key_cols, "covariate", "value"), drop = FALSE]
    },
    wh_read_cache_hashes = function(con, hash_col) {
      ci <- db$tables$cache_index
      if (nrow(ci) == 0) character(0) else unique(ci[[hash_col]])
    },
    wh_transaction = function(con, code) {
      # Commit only if the whole block succeeds, like dbWithTransaction().
      snapshot <- db$tables
      db$transactions <- db$transactions + 1L
      tryCatch(code, error = function(e) {
        db$tables <- snapshot
        stop(e)
      })
    },
    wh_insert = function(con, schema, table, df, columns = NULL) {
      if (is.null(columns)) columns <- db$cols[[table]]
      if (table == "model_species" && db$fail_model_species) stop("insert refused")
      df <- as.data.frame(df)[, intersect(names(df), columns), drop = FALSE]
      db$tables[[table]] <- dplyr::bind_rows(db$tables[[table]], df)
      nrow(df)
    },
    wh_insert_model_run = function(con, run) {
      id <- as.character(length(db$tables$model_run) + 1L)
      db$tables$model_run[[id]] <- c(run, run_id = id)
      id
    },
    .package = "rewicov", .env = env)
}

# Training rows shaped like mart.sim_training_set, with coordinates near the
# example points so the covariate mocks work anywhere.
make_mart_rows <- function(n_studies = 6) {
  tr <- make_training(n_studies = n_studies)
  tr$technology[is.na(tr$technology)] <- NA_character_
  set.seed(9)
  deps <- unique(tr$deployment_pk)
  lon <- -82.5 + stats::runif(length(deps), -0.05, 0.05)
  lat <- 35.5 + stats::runif(length(deps), -0.05, 0.05)
  tr$lon <- lon[match(tr$deployment_pk, deps)]
  tr$lat <- lat[match(tr$deployment_pk, deps)]
  tr$deployment_pk <- as.character(tr$deployment_pk + 100000)  # bigint as text
  tr
}

# A stand-in for site_covariates_cached(): deterministic covariates from the
# site's position, with the landscape columns the model's terms need.
fake_compute <- function(degraded_uids = character(0)) {
  calls <- new.env()
  calls$n <- 0L
  calls$uids <- character(0)
  fun <- function(geom_sf, footprint_ha = NULL, scales, nlcd_year, cache_dir) {
    calls$n <- calls$n + 1L
    calls$uids <- c(calls$uids, geom_sf$uid)
    calls$footprint <- c(calls$footprint, footprint_ha)
    xy <- sf::st_coordinates(sf::st_geometry(geom_sf))
    forest <- 100 + 1000 * (xy[, 1] + 82.6)
    out <- data.frame(uid = geom_sf$uid, elevation = 500 + 1000 * (xy[, 2] - 35.4),
                      forest_1600 = forest, agricgrass_1600 = 600 - forest,
                      urban_1600 = 40, wetland_1600 = 20,
                      nlcd_41_1600 = forest, nlcd_82_1600 = 600 - forest,
                      nlcd_21_1600 = 40, nlcd_90_1600 = 20,
                      coastal = "no", bcr = "28", stringsAsFactors = FALSE)
    bad <- out$uid %in% degraded_uids
    out[bad, grep("^nlcd_", names(out))] <- NA_real_
    attr(out, "nlcd_year") <- nlcd_year
    attr(out, "geom_hash") <- paste0("h_", gsub("[^a-z0-9]", "", tolower(out$uid)))
    out
  }
  list(fun = fun, calls = calls)
}

test_that("training sites: one per solar facility, one per control camera", {
  tr <- make_mart_rows(n_studies = 2)
  sites <- sim_training_sites(unique(tr[, c("deployment_pk", "facility_id",
                                           "technology", "total_area_ha",
                                           "lon", "lat")]))
  expect_s3_class(sites, "sf")
  expect_setequal(sites$uid[sites$role == "facility"],
                  c("facility:fac1", "facility:fac2"))
  # 3 controls per study (k = 6..8 have no facility).
  expect_identical(sum(sites$role == "control"), 6L)
  expect_true(all(startsWith(sites$uid[sites$role == "control"], "deployment:1000")))
  expect_false(any(grepl("e\\+", sites$uid)))
  # The facility footprint is its stated area; a control gets the default.
  expect_equal(sites$footprint_ha[sites$uid == "facility:fac1"], 25)
  expect_true(all(sites$footprint_ha[sites$role == "control"] == 40))
  noarea <- unique(tr[, c("deployment_pk", "facility_id", "technology",
                          "total_area_ha", "lon", "lat")])
  noarea$total_area_ha <- NA
  s2 <- sim_training_sites(noarea, control_footprint_ha = 12)
  expect_true(all(s2$footprint_ha == 12))
  # The facility site sits among its deployments.
  fac1 <- tr[tr$facility_id %in% "fac1", ]
  xy <- sf::st_coordinates(sites[sites$uid == "facility:fac1", ])
  expect_true(xy[1, "X"] > min(fac1$lon) && xy[1, "X"] < max(fac1$lon))

  # Wind facilities are not solar training data.
  wind <- data.frame(deployment_pk = "1", facility_id = "w1", technology = "wind_onshore",
                     total_area_ha = 10, lon = -100, lat = 40)
  expect_identical(nrow(sim_training_sites(wind)), 0L)
})

test_that("covariates_refresh stores only sites without covariates, then resumes", {
  tr <- make_mart_rows(n_studies = 2)
  db <- fake_warehouse(tr)
  local_fake_warehouse(db)
  comp <- fake_compute(degraded_uids = "facility:fac2")
  arche <- withr::local_tempfile(fileext = ".csv")
  writeLines(c("# test archetypes",
               "archetype,lon,lat,footprint_ha,description",
               "Blue Ridge forest,-82.55,35.55,40,Mixed hardwood",
               "Piedmont pasture,-82.45,35.45,40,Hay and pasture"), arche)

  res <- job_covariates_refresh(NULL, nlcd_year = 2019L, scales = 1600,
                                archetypes_path = arche, chunk_size = 3,
                                cache_dir = withr::local_tempdir(),
                                compute_fun = comp$fun)
  expect_identical(res$status, "ok")
  # 2 facilities + 6 controls + 2 archetypes; fac2's land cover "failed".
  expect_identical(res$n_candidates, 10L)
  expect_identical(res$n_written, 9L)
  expect_identical(res$n_degraded, 1L)
  expect_identical(comp$calls$n, 4L)   # chunks of 3

  sc <- db$tables$site_covariate
  expect_setequal(unique(sc$facility_id[!is.na(sc$facility_id)]), "fac1")
  expect_identical(length(unique(sc$deployment_pk[!is.na(sc$deployment_pk)])), 6L)
  expect_setequal(unique(sc$archetype[!is.na(sc$archetype)]),
                  c("Blue Ridge forest", "Piedmont pasture"))
  # Each row has exactly one key; values are numeric, flags 1/0, labels dropped.
  keys <- (!is.na(sc$facility_id)) + (!is.na(sc$deployment_pk)) + (!is.na(sc$archetype))
  expect_true(all(keys == 1))
  expect_false("bcr" %in% sc$covariate)
  expect_true(all(sc$value[sc$covariate == "coastal"] == 0))
  expect_identical(unique(sc$buffer_m[sc$covariate == "forest_1600"]), 1600L)
  expect_identical(unique(sc$source[sc$covariate == "forest_1600"]), "NLCD 2019")
  expect_false(anyNA(sc$value))
  # The facility was computed as a footprint of its stated area.
  expect_true(25 %in% comp$calls$footprint)
  # cache_index: one row per stored site and scale, not for degraded sites.
  ci <- db$tables$cache_index
  expect_identical(nrow(ci), 9L)
  expect_identical(unique(ci$dataset), "site_covariates")
  expect_false("h_facilityfac2" %in% ci$geom_hash)

  # Second run: only the degraded facility is retried.
  db$locked <- character(0)
  comp2 <- fake_compute()
  res2 <- job_covariates_refresh(NULL, nlcd_year = 2019L, scales = 1600,
                                 archetypes_path = arche,
                                 cache_dir = withr::local_tempdir(),
                                 compute_fun = comp2$fun)
  expect_identical(comp2$calls$uids, "facility:fac2")
  expect_identical(res2$n_written, 1L)

  # Third run: nothing to do.
  db$locked <- character(0)
  comp3 <- fake_compute()
  res3 <- job_covariates_refresh(NULL, scales = 1600, archetypes_path = arche,
                                 compute_fun = comp3$fun)
  expect_identical(res3$n_candidates, 0L)
  expect_identical(comp3$calls$n, 0L)
})

test_that("a chunk where every site is incomplete stores nothing and fails nothing", {
  tr <- make_mart_rows(n_studies = 1)
  db <- fake_warehouse(tr)
  local_fake_warehouse(db)
  all_uids <- sim_training_sites(unique(tr[, c("deployment_pk", "facility_id",
                                              "technology", "total_area_ha",
                                              "lon", "lat")]))$uid
  comp <- fake_compute(degraded_uids = all_uids)
  res <- job_covariates_refresh(NULL, scales = 1600, compute_fun = comp$fun)
  expect_identical(res$status, "ok")
  expect_identical(res$n_written, 0L)
  expect_identical(res$n_degraded, 4L)
  expect_identical(nrow(db$tables$site_covariate), 0L)
})

test_that("covariates_refresh survives a failing chunk and respects the lock", {
  tr <- make_mart_rows(n_studies = 2)
  db <- fake_warehouse(tr)
  local_fake_warehouse(db)
  comp <- fake_compute()
  flaky <- function(geom_sf, ...) {
    if ("facility:fac1" %in% geom_sf$uid) stop("WCS timeout")
    comp$fun(geom_sf, ...)
  }
  res <- job_covariates_refresh(NULL, scales = 1600, chunk_size = 4,
                                compute_fun = flaky)
  expect_identical(res$status, "partial")
  expect_identical(res$n_failed_chunks, 1L)
  expect_identical(res$n_written, 4L)

  # The lock is still held by the run above (session-level).
  expect_identical(job_covariates_refresh(NULL, compute_fun = flaky)$status, "locked")
})

test_that("covariates_refresh skips archetypes when the table has no archetype column", {
  tr <- make_mart_rows(n_studies = 1)
  db <- fake_warehouse(tr, site_covariate_cols = c("facility_id", "deployment_pk",
                                                   "buffer_m", "covariate", "value"))
  local_fake_warehouse(db)
  arche <- withr::local_tempfile(fileext = ".csv")
  writeLines(c("archetype,lon,lat,footprint_ha", "A,-82.5,35.5,10"), arche)
  comp <- fake_compute()
  res <- job_covariates_refresh(NULL, scales = 1600, archetypes_path = arche,
                                compute_fun = comp$fun)
  expect_false(any(startsWith(comp$calls$uids, "archetype:")))
  expect_identical(res$n_written, 4L)  # 1 facility + 3 controls

  db2 <- fake_warehouse(tr, site_covariate_cols = c("facility_id", "value"))
  local_fake_warehouse(db2)
  expect_error(job_covariates_refresh(NULL, compute_fun = comp$fun),
               "missing column")
})

test_that("training covariates map facility rows to the facility, controls to themselves", {
  tr <- make_mart_rows(n_studies = 1)
  long <- data.frame(
    facility_id = c("fac1", NA, NA),
    deployment_pk = c(NA, tr$deployment_pk[tr$technology %in% NA][1], "999"),
    covariate = "forest_1600", value = c(10, 20, 30))
  covs <- sim_training_covariates(tr, long)
  fac_deps <- unique(tr$deployment_pk[tr$facility_id %in% "fac1"])
  expect_true(all(covs$forest_1600[covs$deployment_pk %in% fac_deps] == 10))
  ctl <- tr$deployment_pk[tr$technology %in% NA][1]
  expect_identical(covs$forest_1600[covs$deployment_pk == ctl], 20)
  expect_identical(sum(is.na(covs$forest_1600)), 2L)  # the other controls
  expect_identical(nrow(covs), length(unique(tr$deployment_pk)))
})

test_that("fit_sim_model writes the artifact, model_run and model_species", {
  tr <- make_mart_rows(n_studies = 6)
  # "Rare" detected by two studies of one owner: fitted never, released never.
  rare <- tr[tr$scientific_name == "Lynx rufus", ]
  rare$scientific_name <- "Rare species"
  rare$taxon_id <- 99
  rare$detections <- ifelse(rare$study_id %in% c("study1", "study4"), 1, 0)
  tr <- rbind(tr, rare)
  db <- fake_warehouse(tr)
  local_fake_warehouse(db)
  comp <- fake_compute()
  job_covariates_refresh(NULL, scales = 1600, compute_fun = comp$fun)

  models <- withr::local_tempdir()
  when <- as.POSIXct("2026-10-12 03:00:00", tz = "UTC")
  res <- job_fit_sim_model(NULL, models_dir = models, min_studies = 5,
                           min_owners = 3, fit_fun = fake_fit, now = when)
  expect_identical(res$status, "ok")
  expect_identical(res$artifact_path,
                   file.path(models, "solar_camtrap", "2026-10-12.rds"))
  expect_true(file.exists(res$artifact_path))
  expect_identical(res$n_released, 2L)

  art <- readRDS(res$artifact_path)
  expect_identical(art$fitted_at, "2026-10-12T03:00:00Z")
  expect_identical(art$training$n_deployments, 48L)
  expect_true(all(c("center", "cov", "threshold") %in% names(art$extrapolation)))

  run <- db$tables$model_run[[res$run_id]]
  expect_identical(run$artifact_path, res$artifact_path)
  expect_identical(as.integer(run$n_studies), 6L)
  expect_identical(as.integer(run$n_owners), 3L)
  m <- jsonlite::fromJSON(run$metrics)
  expect_identical(m$n_released, 2L)
  expect_identical(m$thresholds$min_studies, 5L)

  ms <- db$tables$model_species
  expect_identical(nrow(ms), 3L)
  expect_true(all(ms$run_id == res$run_id))
  expect_false(ms$released[ms$scientific_name == "Rare species"])
  expect_identical(ms$n_studies[ms$scientific_name == "Rare species"], 2L)
  expect_identical(ms$n_owners[ms$scientific_name == "Rare species"], 1L)
  expect_true(all(ms$released[ms$scientific_name != "Rare species"]))

  # A second fit on the same day does not overwrite the first artifact.
  db$locked <- character(0)
  res2 <- job_fit_sim_model(NULL, models_dir = models, min_studies = 5,
                            min_owners = 3, fit_fun = fake_fit,
                            now = when + 3600)
  expect_identical(basename(res2$artifact_path), "2026-10-12-040000.rds")
  expect_identical(length(db$tables$model_run), 2L)
})

test_that("fit_sim_model removes the artifact when the database write fails", {
  tr <- make_mart_rows(n_studies = 6)
  db <- fake_warehouse(tr, fail_model_species = TRUE)
  local_fake_warehouse(db)
  job_covariates_refresh(NULL, scales = 1600, compute_fun = fake_compute()$fun)
  models <- withr::local_tempdir()
  db$locked <- character(0)
  expect_error(job_fit_sim_model(NULL, models_dir = models, min_studies = 5,
                                 min_owners = 3, fit_fun = fake_fit),
               "artifact removed")
  expect_length(list.files(models, recursive = TRUE), 0)
  expect_identical(length(db$tables$model_run), 0L)  # rolled back
})

test_that("fit_sim_model: empty mart, missing covariates and dry runs", {
  db <- fake_warehouse(make_mart_rows(1)[0, ])
  local_fake_warehouse(db)
  expect_identical(job_fit_sim_model(NULL)$status, "no_data")

  tr <- make_mart_rows(n_studies = 6)
  db2 <- fake_warehouse(tr)
  local_fake_warehouse(db2)
  expect_error(job_fit_sim_model(NULL, min_studies = 5, min_owners = 3,
                                 fit_fun = fake_fit),
               "has covariates")

  db3 <- fake_warehouse(tr)
  local_fake_warehouse(db3)
  job_covariates_refresh(NULL, scales = 1600, compute_fun = fake_compute()$fun)
  db3$locked <- character(0)
  models <- withr::local_tempdir()
  res <- job_fit_sim_model(NULL, models_dir = models, min_studies = 5,
                           min_owners = 3, fit_fun = fake_fit, dry_run = TRUE)
  expect_identical(res$status, "dry_run")
  expect_length(list.files(models, recursive = TRUE), 0)
  expect_length(db3$tables$model_run, 0)
})

test_that("cache_index rows follow the table's own column names", {
  rows <- .cache_index_rows(c("a", "b"), c(400, 1600), 2021L, "/cache/sc",
                            c("geometry_hash", "buffer_m", "dataset",
                              "source_year", "cache_path"))
  expect_identical(names(rows), c("geometry_hash", "cache_path", "buffer_m",
                                  "dataset", "source_year"))
  expect_identical(nrow(rows), 4L)
  expect_identical(rows$cache_path[1], "/cache/sc/a.rds")
  expect_null(.cache_index_rows("a", 400, 2021L, "/c", c("dataset")))
})

test_that("site_covariates_complete needs land cover and elevation", {
  w <- data.frame(uid = c("a", "b", "c"), elevation = c(1, NA, 3),
                  nlcd_41_400 = c(1, 1, NA), nlcd_82_400 = c(NA, 2, NA))
  expect_identical(site_covariates_complete(w), c(TRUE, FALSE, FALSE))
  expect_identical(site_covariates_complete(data.frame(uid = "a")), FALSE)
})
