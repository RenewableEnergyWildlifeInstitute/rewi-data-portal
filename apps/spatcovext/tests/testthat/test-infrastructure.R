# Package plumbing: cache location, database URL parsing, theme, health check.

test_that("the cache root follows REWICOV_CACHE_DIR", {
  dir <- withr::local_tempdir()
  withr::local_envvar(REWICOV_CACHE_DIR = dir)
  expect_identical(rewicov_cache_root(), dir)
  expect_identical(rewicov_cache_dir("rasters"), file.path(dir, "rasters"))
  expect_true(dir.exists(file.path(dir, "rasters")))
  expect_identical(dirname(cache_path_for("elevation", c(1, 2, 3, 4), 30)),
                   file.path(dir, "rasters"))
  expect_match(basename(cache_path_for("elevation", c(1, 2, 3, 4), 30)),
               "^elevation_1_2_3_4_30m\\.tif$")
})

test_that("an unwritable cache dir falls back to the session temp dir", {
  skip_on_os("windows")
  skip_if(identical(Sys.info()[["user"]], "root"), "root can write anywhere")
  withr::local_envvar(REWICOV_CACHE_DIR = "/proc/rewicov-cannot-write")
  root <- rewicov_cache_root()
  expect_identical(root, file.path(tempdir(), "rewicov_cache"))
  expect_true(dir.exists(root))
})

test_that("postgresql URLs are parsed with escapes and query options", {
  a <- rewi_parse_pg_url("postgresql://wh_app:p%40ss%2Fw@db:5432/rewi_evidence?sslmode=disable")
  expect_identical(a$user, "wh_app")
  expect_identical(a$password, "p@ss/w")
  expect_identical(a$host, "db")
  expect_identical(a$port, 5432L)
  expect_identical(a$dbname, "rewi_evidence")
  expect_identical(a$sslmode, "disable")

  b <- rewi_parse_pg_url("postgres://db/rewi_evidence")
  expect_identical(b, list(host = "db", dbname = "rewi_evidence"))
  expect_error(rewi_parse_pg_url("mysql://x"), "postgresql")
  expect_error(rewi_parse_pg_url(""), "empty")
})

test_that("the bslib theme carries the REWI tokens", {
  skip_if_not_installed("bslib")
  th <- rewi_bs_theme()
  vars <- bslib::bs_get_variables(th, c("primary", "secondary", "body-bg",
                                        "border-radius", "link-color"))
  expect_identical(toupper(unname(vars[["primary"]])), "#DD7527")
  expect_identical(toupper(unname(vars[["secondary"]])), "#425563")
  expect_identical(toupper(unname(vars[["body-bg"]])), "#FFFFFF")
  expect_identical(toupper(unname(vars[["link-color"]])), "#A95510")
  expect_identical(unname(vars[["border-radius"]]), "0")
})

test_that("/healthz answers ok without a session", {
  skip_if_not_installed("shiny")
  res <- healthz_response()
  expect_identical(res$status, 200L)
  expect_identical(res$content, "ok\n")
})

test_that("the covariate app's ui answers /healthz and renders the page", {
  skip_if_not_installed("shiny")
  skip_if_not_installed("leaflet")
  app_dir <- testthat::test_path("..", "..", "inst", "app")
  skip_if_not(dir.exists(app_dir), "inst/app not available")
  env <- new.env(parent = globalenv())
  withr::with_dir(app_dir, sys.source("ui.R", envir = env))
  expect_identical(env$ui(list(PATH_INFO = "/healthz"))$status, 200L)
  html <- as.character(htmltools::renderTags(env$ui(list(PATH_INFO = "/")))$html)
  expect_match(html, "Spatial Covariate Extractor")
  expect_false(grepl("#005f73|#ee9b00|#0a9396", html))
})
