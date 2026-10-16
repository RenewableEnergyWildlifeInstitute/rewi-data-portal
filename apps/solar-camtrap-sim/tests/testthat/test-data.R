# Model and archetype loading without a warehouse; artifact path safety.

test_that("artifact paths from the database must stay inside the models dir", {
  models <- withr::local_tempdir()
  dir.create(file.path(models, "solar_camtrap"))
  good <- file.path(models, "solar_camtrap", "2026-10-12.rds")
  saveRDS(list(), good)
  expect_identical(safe_artifact_path(good, models), normalizePath(good))

  outside <- withr::local_tempfile(fileext = ".rds")
  saveRDS(list(), outside)
  expect_error(safe_artifact_path(outside, models), "outside")
  expect_error(safe_artifact_path(file.path(models, "solar_camtrap", "..", "..",
                                            basename(outside)), models), "outside")
  link <- file.path(models, "solar_camtrap", "link.rds")
  skip_on_os("windows")
  file.symlink(outside, link)
  expect_error(safe_artifact_path(link, models), "outside")
  expect_error(safe_artifact_path(file.path(models, "x.txt"), models), "rds")
  expect_error(safe_artifact_path(NA_character_, models), "no artifact")
})

test_that("current_model explains what is missing", {
  withr::local_envvar(REWI_SIM_MODEL_PATH = "", REWI_WH_APP_URL = "", PGHOST = "")
  m <- current_model()
  expect_match(m$error, "REWI_WH_APP_URL")

  bad <- withr::local_tempfile(fileext = ".rds")
  saveRDS(list(foo = 1), bad)
  withr::local_envvar(REWI_SIM_MODEL_PATH = bad)
  expect_match(current_model()$error, "unexpected structure")
})

test_that("the database's released list has the final word", {
  art <- readRDS(fixture_model_path())
  expect_identical(rewicov::sim_released_species(art, FIXTURE_SPECIES[1]),
                   FIXTURE_SPECIES[1])
  expect_length(rewicov::sim_released_species(art, character(0)), 0)
})

test_that("archetypes load from a file in the wide layout", {
  withr::local_envvar(REWI_SIM_ARCHETYPES_PATH = fixture_archetypes_path())
  a <- load_archetypes()
  expect_identical(a$archetype, c("Forested ridge", "Open cropland", "Far outside"))
  expect_true(all(c("forest_1600", "elevation") %in% names(a)))
  withr::local_envvar(REWI_SIM_ARCHETYPES_PATH = "/nonexistent.csv")
  expect_null(load_archetypes())
})

test_that("settings come from the environment with safe defaults", {
  withr::local_envvar(REWI_SIM_NLCD_YEAR = "2019", REWI_MODELS_DIR = "/m")
  s <- sim_settings()
  expect_identical(s$nlcd_year, 2019L)
  expect_identical(s$models_dir, "/m")
  withr::local_envvar(REWI_SIM_NLCD_YEAR = "soon")
  expect_identical(sim_settings()$nlcd_year, 2021L)
})
