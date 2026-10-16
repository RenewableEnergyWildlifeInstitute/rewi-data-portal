# site_covariates() on data/example/test_pts.geojson with every network
# fetcher mocked, so the composition, buffering, naming and cluster logic are
# tested offline and deterministically.

# Land cover: 30 m vertical stripes cycling through five NLCD classes, so every
# buffer is close to 20 % of each and no class dominates (label "mixed").
STRIPE_CLASSES <- c(41L, 82L, 21L, 11L, 90L)

mock_raster_snippet <- function(calls) {
  function(aoi, dataset, resolution = 10, nlcd_year = 2021L) {
    calls$n <- c(calls$n, dataset)
    calls$years <- c(calls$years, nlcd_year)
    bb <- sf::st_bbox(sf::st_transform(aoi, sf::st_crs(5070)))
    r <- terra::rast(xmin = floor(bb[["xmin"]] / 30) * 30 - 300,
                     xmax = ceiling(bb[["xmax"]] / 30) * 30 + 300,
                     ymin = floor(bb[["ymin"]] / 30) * 30 - 300,
                     ymax = ceiling(bb[["ymax"]] / 30) * 30 + 300,
                     resolution = 30, crs = "EPSG:5070")
    if (dataset == "landcover") {
      col_idx <- (seq_len(terra::ncell(r)) - 1L) %% terra::ncol(r)
      terra::values(r) <- STRIPE_CLASSES[(col_idx %% 5L) + 1L]
    } else {
      terra::values(r) <- 500 + terra::init(r, "x")[] / 1e4
    }
    list(raster = r, error = NULL)
  }
}

# One 4 ha lake (LakePond, so "lake") 400 m east of the first point.
mock_waterbodies <- function(first_pt) {
  function(aoi) {
    p <- sf::st_coordinates(sf::st_transform(first_pt, 5070))
    sq <- sf::st_polygon(list(rbind(
      c(p[1] + 300, p[2] - 100), c(p[1] + 500, p[2] - 100),
      c(p[1] + 500, p[2] + 100), c(p[1] + 300, p[2] + 100),
      c(p[1] + 300, p[2] - 100))))
    wb <- sf::st_sf(ftype = 390L, areasqkm = 0.04,
                    geometry = sf::st_sfc(sq, crs = 5070))
    list(waterbodies = wb, rivers = NULL, error = NULL)
  }
}

mock_chelsa <- function(url, bbox_ext, label = "CHELSA layer") {
  r <- terra::rast(bbox_ext, resolution = 0.01, crs = "EPSG:4326")
  terra::values(r) <- 12.5
  r
}

local_offline_fetchers <- function(pts, calls, env = parent.frame()) {
  testthat::local_mocked_bindings(
    fetch_raster_snippet = mock_raster_snippet(calls),
    fetch_waterbody_features = mock_waterbodies(pts[1, ]),
    fetch_hydro_features = function(aoi) list(features = NULL, error = "mocked"),
    fetch_region_layers = function() list(eco = NULL),
    fetch_bcr_layer = function(bbox_ll) NULL,
    get_na_coastline = function() NULL,
    get_great_lakes = function() NULL,
    read_chelsa_window = mock_chelsa,
    .package = "rewicov", .env = env)
}

read_test_pts <- function(n = 3) {
  pts <- sf::st_read(example_file("test_pts.geojson"), quiet = TRUE)
  pts[seq_len(n), ]
}

test_that("site_covariates returns one predictor_definitions-named row per site", {
  pts <- read_test_pts(3)
  calls <- new.env()
  local_offline_fetchers(pts, calls)

  out <- site_covariates(pts, footprint_ha = 10, scales = c(400, 3000),
                         nlcd_year = 2019L)

  expect_s3_class(out, "data.frame")
  expect_equal(nrow(out), 3)
  expect_identical(out$uid, paste0("site_", 1:3))
  expect_identical(names(out)[1], "uid")
  expect_identical(attr(out, "nlcd_year"), 2019L)

  # Names as in data/example/predictor_definitions.csv.
  expected <- c("facearea_ha", "elevation", "ruggedIndx", "coastal",
                "Glakes20km", "bcr", "eco1", "eco2", "eco3", "landcover",
                "River12_ha", "pr_01", "t_07", "w_07",
                "forest_400", "forest_3000", "agricgrass_400", "conifer_3000",
                "urban_400", "nlcd_41_400",
                "lake400", "lake3", "pond400", "wetland400", "wetland3",
                "streams400", "streams3", "stillw400", "stillw3",
                "water400", "water3")
  expect_true(all(expected %in% names(out)),
              info = paste(setdiff(expected, names(out)), collapse = ", "))
  expect_false(any(grepl("_0$", names(out))))

  # Points were buffered to a 10 ha circle before anything else.
  expect_equal(out$facearea_ha, rep(10, 3), tolerance = 0.01)

  # NLCD (not CEC) was used, at the requested year, once per AOI cluster for
  # land cover and once per cluster for the DEM.
  expect_true(all(calls$years[calls$n == "landcover"] == 2019L))
  expect_false(any(grepl("^V[0-9]+", names(out))))

  # Each class is ~20 % of the classified area at every scale. The classified
  # total matches the disk area up to the cells the boundary touches
  # (terra::mask() counts touched cells), about 5 % at 400 m on a 30 m grid.
  total_400 <- rowSums(out[, grep("^nlcd_[0-9]+_400$", names(out))])
  disk_ha <- pi * (sqrt(10 * 1e4 / pi) + 400)^2 / 1e4
  expect_equal(total_400, rep(disk_ha, 3), tolerance = 0.08)
  expect_true(all(c("wetland_400", "water_3000") %in% names(out)))
  expect_equal(out$forest_400 / total_400, rep(0.2, 3), tolerance = 0.1)
  expect_equal(out$agricgrass_400 / total_400, rep(0.2, 3), tolerance = 0.1)
  expect_identical(out$landcover, rep("mixed", 3))

  # The mocked 4 ha lake lies 300-500 m east of site 1: inside site 1's
  # 400 m buffer, and inside every site's 3 km buffer (they are ~1.5 km apart).
  expect_equal(out$lake400[1], 4, tolerance = 0.01)
  expect_equal(out$lake3, rep(4, 3), tolerance = 0.01)
  expect_equal(out$stillw3, out$lake3 + out$pond3 + out$wetland3)
  expect_equal(out$River12_ha, rep(0, 3))

  # Unavailable sources degrade to NA without failing the row.
  expect_true(all(is.na(out$bcr)))
  expect_true(all(is.na(out$coastal)))
  expect_equal(out$pr_01, rep(12.5, 3))
  expect_true(all(out$elevation > 500))
})

test_that("site_covariates fetches far-apart sites over separate windows", {
  pts <- read_test_pts(2)
  far <- sf::st_sf(geometry = sf::st_sfc(
    sf::st_geometry(pts)[[1]],
    sf::st_point(c(-100.0, 40.0)), crs = sf::st_crs(pts)))
  calls <- new.env()
  local_offline_fetchers(pts, calls)

  out <- site_covariates(far, footprint_ha = 5, scales = 400)

  expect_equal(nrow(out), 2)
  expect_equal(sum(calls$n == "landcover"), 2)
  expect_equal(out$facearea_ha, c(5, 5), tolerance = 0.01)
})

test_that("site_covariates keeps polygons as drawn and validates inputs", {
  pts <- read_test_pts(1)
  calls <- new.env()
  local_offline_fetchers(pts, calls)
  poly <- sf::st_buffer(sf::st_transform(pts, 5070), 200)
  poly$uid <- "drawn"

  out <- site_covariates(poly, footprint_ha = 99, scales = 400)
  expect_identical(out$uid, "drawn")
  expect_equal(out$facearea_ha, pi * 200^2 / 1e4, tolerance = 0.01)

  expect_error(site_covariates(pts, scales = c(-1)), "positive")
  expect_error(site_covariates(pts, nlcd_year = 2020L), "nlcd_year")
  expect_error(site_covariates(data.frame(x = 1)), "sf")
})

test_that("site_covariate names round-trip to buffer distances", {
  expect_identical(site_covariate_name(c("lake_3000", "lake_400", "streams_1600",
                                         "water_12000", "uid"), "hydro"),
                   c("lake3", "lake400", "streams1600", "water12", "uid"))
  # NLCD aggregates share the base names wetland/water but keep the
  # <metric>_<buffer> form, except urban/water at 12 km.
  expect_identical(site_covariate_name(c("wetland_400", "water_400",
                                         "urban_12000", "water_12000",
                                         "forest_12000", "elevation"),
                                       "landcover"),
                   c("wetland_400", "water_400", "urban_12", "water_12",
                     "forest_12000", "elevation"))

  expect_identical(
    site_covariate_buffer_m(c("lake3", "lake400", "streams1600", "urban_12",
                              "water12", "forest_1600", "nlcd_41_400",
                              "River12_ha", "pr_07", "elevation")),
    c(3000L, 400L, 1600L, 12000L, 12000L, 1600L, 400L, 12000L, 0L, 0L))
})

test_that("site_covariates_long stores numerics only, flags as 1/0", {
  wide <- data.frame(uid = c("a", "b"), coastal = c("yes", NA),
                     bcr = c("28 - Appalachian", "29"), forest_400 = c(1.5, 2),
                     lake3 = c(0, 4), stringsAsFactors = FALSE)
  attr(wide, "nlcd_year") <- 2019L
  long <- site_covariates_long(wide)

  expect_setequal(unique(long$covariate), c("coastal", "forest_400", "lake3"))
  expect_identical(long$value[long$uid == "a" & long$covariate == "coastal"], 1)
  expect_true(is.na(long$value[long$uid == "b" & long$covariate == "coastal"]))
  expect_identical(unique(long$source[long$covariate == "forest_400"]), "NLCD 2019")
  expect_identical(unique(long$source_year[long$covariate == "forest_400"]), 2019L)
  expect_identical(unique(long$buffer_m[long$covariate == "lake3"]), 3000L)

  # No complete sites (every source down) is an empty result, not an error.
  empty <- site_covariates_long(wide[0, ])
  expect_identical(nrow(empty), 0L)
  expect_identical(names(empty), c("uid", "covariate", "buffer_m", "value",
                                   "source", "source_year"))

  back <- site_covariates_wide(long)
  expect_equal(back$forest_400[match(c("a", "b"), back$uid)], c(1.5, 2))
})

test_that("site_covariates_cached reuses rows by geometry hash", {
  pts <- read_test_pts(2)
  calls <- new.env()
  local_offline_fetchers(pts, calls)
  cache <- withr::local_tempdir()

  first <- site_covariates_cached(pts, footprint_ha = 10, scales = 400,
                                  cache_dir = cache)
  expect_identical(attr(first, "cache_hit"), c(FALSE, FALSE))
  expect_length(list.files(cache, pattern = "\\.rds$"), 2)
  n_fetch <- length(calls$n)

  second <- site_covariates_cached(pts, footprint_ha = 10, scales = 400,
                                   cache_dir = cache)
  expect_identical(attr(second, "cache_hit"), c(TRUE, TRUE))
  expect_identical(length(calls$n), n_fetch)
  expect_equal(second$forest_400, first$forest_400)
  expect_identical(attr(second, "geom_hash"), attr(first, "geom_hash"))

  # A different footprint is a different site.
  h1 <- site_geometry_hash(pts[1, ], 10, 400, 2021L)
  expect_false(identical(h1, site_geometry_hash(pts[1, ], 11, 400, 2021L)))
  expect_false(identical(h1, site_geometry_hash(pts[1, ], 10, 400, 2019L)))
  expect_identical(h1, site_geometry_hash(sf::st_transform(pts[1, ], 5070),
                                          10, 400, 2021L))
})
