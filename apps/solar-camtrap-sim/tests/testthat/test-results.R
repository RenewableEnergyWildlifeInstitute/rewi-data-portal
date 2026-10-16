# Inputs -> scenario -> predictions -> tables, with the fixture model.

test_that("the fixture model shows only released species", {
  m <- fixture_model()
  expect_null(m$error)
  expect_identical(m$source, "file")
  expect_setequal(m$released, FIXTURE_SPECIES)
  expect_false(FIXTURE_HIDDEN %in% m$released)
})

test_that("a scenario carries Y inputs and the landscape, not ids", {
  land <- cbind(uid = "site", archetype = "x", fixture_landscape(300, 400))
  s <- build_scenario(fixture_y(footprint_ha = 55), land)
  expect_identical(nrow(s), 1L)
  expect_identical(s$facility, 1L)
  expect_identical(s$total_area_ha, 55)
  expect_false(any(c("uid", "archetype") %in% names(s)))
  expect_identical(s$forest_1600, 300)
  # A drawn polygon's own area wins over the footprint input.
  expect_identical(build_scenario(fixture_y(), land, drawn_area_ha = 12.5)$total_area_ha,
                   12.5)
})

test_that("simulate gives rates per 100 camera-days, intervals and comparisons", {
  m <- fixture_model()
  base <- build_scenario(fixture_y(), fixture_landscape(350, 450))
  r <- simulate(m, base)
  p <- r$predictions
  expect_setequal(unique(p$scientific_name), FIXTURE_SPECIES)
  expect_false(FIXTURE_HIDDEN %in% p$scientific_name)
  expect_true(all(c("Your design", "No facility", "Vegetation: graze",
                    "Fence: wildlife-permeable") %in% p$scenario))
  expect_true(all(p$lower < p$rate_per_100 & p$rate_per_100 < p$upper))
  expect_true(all(is.finite(p$rate_per_100)))
  expect_false(r$extrapolation$extrapolating)
  expect_length(r$missing_terms, 0)

  # The fixture's deer avoid facilities: fewer than without one.
  deer <- p[p$scientific_name == "Odocoileus virginianus", ]
  expect_lt(deer$rate_per_100[deer$scenario == "Your design"],
            deer$rate_per_100[deer$scenario == "No facility"])
})

test_that("an input far outside the training data raises the extrapolation flag", {
  m <- fixture_model()
  far <- build_scenario(fixture_y(panel_height_min_m = 4.5, footprint_ha = 5000),
                        fixture_landscape(890, 4000))
  r <- simulate(m, far)
  expect_true(r$extrapolation$extrapolating)
  expect_gt(r$extrapolation$d2, r$extrapolation$threshold)
  html <- as.character(caveats_ui(m, r))
  expect_match(html, "outside the range of the training data")
})

test_that("a landscape with missing covariates is flagged, not silently used", {
  m <- fixture_model()
  land <- fixture_landscape(300, NA)
  r <- simulate(m, build_scenario(fixture_y(), land))
  expect_identical(r$missing_terms, "elev_km")
  expect_true(r$extrapolation$extrapolating)
  expect_match(as.character(caveats_ui(m, r)), "could not be computed")
})

test_that("tables and CSV download have the expected shape", {
  m <- fixture_model()
  base <- build_scenario(fixture_y(), fixture_landscape(350, 450))
  r <- simulate(m, base)

  st <- summary_table(r$predictions)
  expect_identical(names(st), c("Species", "Your design", "No facility",
                                "Change vs no facility"))
  expect_setequal(st$Species, FIXTURE_SPECIES)
  expect_match(st$`Your design`[1], "^[0-9.]+ \\([0-9.]+ to [0-9.]+\\)$")
  expect_match(st$`Change vs no facility`[1], "^[+-][0-9]+%$")

  alt <- alternatives_table(r$predictions)
  expect_identical(names(alt)[1:3], c("Species", "Your design", "No facility"))
  expect_identical(nrow(alt), 2L)

  csv <- download_frame(m, base, r)
  expect_true(all(c("scenario", "scientific_name", "detections_per_100_camera_days",
                    "lower_80", "upper_80", "model_fitted_at", "extrapolating",
                    "vegetation_mgmt", "panel_height_min_m") %in% names(csv)))
  expect_identical(nrow(csv), nrow(r$predictions))
  expect_false(FIXTURE_HIDDEN %in% csv$scientific_name)
  f <- withr::local_tempfile(fileext = ".csv")
  utils::write.csv(csv, f, row.names = FALSE)
  expect_identical(nrow(utils::read.csv(f)), nrow(csv))
})

test_that("the model card describes the model and lists released species only", {
  m <- fixture_model()
  html <- as.character(model_card_ui(m))
  expect_match(html, "Model card")
  expect_match(html, "at least 5 studies from 3 owners")
  for (sp in FIXTURE_SPECIES) expect_match(html, sp, fixed = TRUE)
  expect_false(grepl(FIXTURE_HIDDEN, html, fixed = TRUE))
  expect_match(as.character(model_card_ui(list(error = "No model"))), "No model")
})
