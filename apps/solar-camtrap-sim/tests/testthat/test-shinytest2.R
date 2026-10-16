# Browser smoke test with shinytest2: start the app with the fixture model,
# pick an archetype, simulate, and read the results table.
# Runs where Chrome is available, and is mandatory where
# REWI_REQUIRE_BROWSER_TEST=true (the image's test stage, which installs
# Chrome for Testing), so a broken browser setup fails the build instead of
# quietly skipping.

test_that("shinytest2: simulate an archetype end to end", {
  required <- identical(Sys.getenv("REWI_REQUIRE_BROWSER_TEST"), "true")
  if (!required) {
    skip_if_not_installed("shinytest2")
    skip_if_not_installed("chromote")
    skip_if(is.null(tryCatch(chromote::find_chrome(), error = function(e) NULL)),
            "Chrome not available")
  }
  # Chrome's sandbox needs user namespaces, which unprivileged build
  # containers do not have. Only the throwaway test stage opts out.
  if (identical(Sys.getenv("REWI_CHROME_NO_SANDBOX"), "true")) {
    old <- chromote::set_chrome_args(c(chromote::default_chrome_args(),
                                       "--no-sandbox"))
    on.exit(chromote::set_chrome_args(old), add = TRUE)
  }
  withr::local_envvar(REWI_SIM_MODEL_PATH = fixture_model_path(),
                      REWI_SIM_ARCHETYPES_PATH = fixture_archetypes_path(),
                      REWI_WH_APP_URL = "", PGHOST = "")
  app <- shinytest2::AppDriver$new(app_dir, name = "solar-sim-smoke",
                                   load_timeout = 60 * 1000, timeout = 20 * 1000,
                                   seed = 1, variant = NULL)
  on.exit(app$stop(), add = TRUE)

  app$set_inputs(z_source = "archetype")
  app$set_inputs(archetype = "Forested ridge")
  app$click("simulate")
  app$wait_for_value(output = "summary_table", ignore = list(NULL, ""))
  table <- app$get_value(output = "summary_table")
  expect_match(table, "Odocoileus virginianus", fixed = TRUE)
  expect_match(table, "Sylvilagus floridanus", fixed = TRUE)
  expect_false(grepl(FIXTURE_HIDDEN, table, fixed = TRUE))

  # Hidden outputs are suspended; open the tab before reading it.
  app$click(selector = "a[data-value='Model card']")
  app$wait_for_idle()
  card <- app$get_html("#model_card")
  expect_match(card, "Model card", fixed = TRUE)
  expect_match(card, "Odocoileus virginianus", fixed = TRUE)
  expect_false(grepl(FIXTURE_HIDDEN, card, fixed = TRUE))
})
