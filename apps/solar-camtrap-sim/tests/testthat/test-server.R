# The server logic, driven with shiny::testServer() (no browser).

# MockShinySession warns whenever session$request is read (the server reads
# the proxy's identity headers from it); that one warning is expected here.
test_server <- function(expr) {
  withCallingHandlers(
    shiny::testServer(sim_server, {{ expr }}),  # forwarded quosure
    warning = function(w) {
      if (grepl("session$request", conditionMessage(w), fixed = TRUE)) {
        invokeRestart("muffleWarning")
      }
    })
}

test_that("archetype + simulate produces released-species predictions", {
  withr::local_envvar(REWI_SIM_MODEL_PATH = fixture_model_path(),
                      REWI_SIM_ARCHETYPES_PATH = fixture_archetypes_path(),
                      REWI_WH_APP_URL = "", PGHOST = "")
  test_server({
    session$setInputs(region_kind = "state", z_source = "archetype",
                      archetype = "Open cropland", capacity_mw = 20,
                      footprint_ha = 40, panel_mount = "fixed_tilt",
                      panel_height_min_m = 1.2, row_spacing_m = 6,
                      fence_type = "chain_link", wildlife_permeable_fence = FALSE,
                      vegetation_cover = "turf_grass", vegetation_mgmt = "graze",
                      lighting = "none")
    expect_identical(rv$landscape_label, "Archetype: Open cropland")
    session$setInputs(simulate = 1)
    p <- rv$result$predictions
    expect_setequal(unique(p$scientific_name), FIXTURE_SPECIES)
    expect_true("Vegetation: mow" %in% p$scenario)
    expect_false(rv$result$extrapolation$extrapolating)
    expect_match(output$summary_table, "Odocoileus virginianus")
    expect_false(grepl(FIXTURE_HIDDEN, output$summary_table, fixed = TRUE))

    session$setInputs(archetype = "Far outside")
    expect_identical(rv$landscape_label, "Archetype: Far outside")
    session$setInputs(simulate = 2)
    expect_true(rv$result$extrapolation$extrapolating)
    expect_match(output$extrapolation_banner$html, "Extrapolation")
  })
})

test_that("simulating without a landscape or model does not crash", {
  withr::local_envvar(REWI_SIM_MODEL_PATH = fixture_model_path(),
                      REWI_SIM_ARCHETYPES_PATH = "", REWI_WH_APP_URL = "",
                      PGHOST = "")
  test_server({
    session$setInputs(region_kind = "state", z_source = "site", simulate = 1)
    expect_null(rv$result)
    session$setInputs(compute_landscape = 1)   # no site picked yet
    expect_null(rv$job)
  })
  withr::local_envvar(REWI_SIM_MODEL_PATH = "")
  test_server({
    expect_match(rv$model$error, "No warehouse")
    expect_match(output$model_status$html, "No warehouse")
  })
})

test_that("the signed-in user comes from the proxy's headers", {
  s <- list(request = list(HTTP_X_REWI_USER_ID = "u1", HTTP_X_REWI_USER_NAME = "ann"))
  expect_identical(rewi_user(s), list(id = "u1", name = "ann"))
  expect_identical(rewi_user(list(request = list()))$name, "")
})
