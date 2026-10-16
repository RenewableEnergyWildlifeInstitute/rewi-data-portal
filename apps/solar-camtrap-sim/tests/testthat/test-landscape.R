# The site (click or drawn polygon) and its cached landscape.

test_that("a map click becomes a point site, a drawn polygon a polygon", {
  s <- site_from_map(click = list(lng = -98.5, lat = 35.2))
  expect_s3_class(s, "sf")
  expect_identical(as.character(sf::st_geometry_type(s)), "POINT")
  expect_true(is.na(site_polygon_area_ha(s)))

  ring <- list(list(-98.50, 35.20), list(-98.49, 35.20), list(-98.49, 35.21),
               list(-98.50, 35.21), list(-98.50, 35.20))
  feature <- list(type = "Feature", properties = list(),
                  geometry = list(type = "Polygon", coordinates = list(ring)))
  p <- site_from_map(feature = feature, click = list(lng = 0, lat = 0))
  expect_identical(as.character(sf::st_geometry_type(p)), "POLYGON")
  # 0.01 deg x 0.01 deg at 35.2 N: 0.91 km x 1.11 km, about 101 ha.
  expect_equal(site_polygon_area_ha(p), 101, tolerance = 0.03)

  expect_null(site_from_map())
  expect_null(site_from_map(click = list(lng = "x", lat = 1)))
})

test_that("a landscape computed before is read from the shared cache", {
  cache <- withr::local_tempdir()
  site <- site_from_map(click = list(lng = -98.5, lat = 35.2))
  expect_null(landscape_from_cache(site, 40, 2021L, cache_dir = cache))

  hash <- rewicov::site_geometry_hash(site, 40, LANDSCAPE_SCALES, 2021L)
  row <- cbind(uid = "site", fixture_landscape(300, 400))
  saveRDS(row, file.path(cache, paste0(hash, ".rds")))
  hit <- landscape_from_cache(site, 40, 2021L, cache_dir = cache)
  expect_identical(hit$forest_1600, 300)
  # A different footprint is a different landscape.
  expect_null(landscape_from_cache(site, 41, 2021L, cache_dir = cache))
})

test_that("a landscape job runs site_covariates in a background process", {
  skip_if_not_installed("callr")
  skip_if(Sys.getenv("REWICOV_NETWORK_TESTS") != "true",
          "computes real covariates; set REWICOV_NETWORK_TESTS=true")
  site <- site_from_map(click = list(lng = -78.9, lat = 35.9))
  job <- landscape_job_start(site, 40, 2021L, cache_dir = withr::local_tempdir())
  job$wait(timeout = 15 * 60 * 1000)
  res <- job$get_result()
  expect_identical(nrow(res), 1L)
  expect_true(rewicov::site_covariates_complete(res))
})
