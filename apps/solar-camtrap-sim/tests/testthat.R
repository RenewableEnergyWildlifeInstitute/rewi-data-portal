# Test entry point for the solar camera-trap simulator.
#
#   Rscript tests/testthat.R             # from apps/solar-camtrap-sim/
#   docker build --build-context rewicov=apps/spatcovext --target test apps/solar-camtrap-sim
#
# The app's R/ files are sourced by helper-app.R; the model is a fixture
# artifact built at test time (helper-fixture.R), so no warehouse is needed.
# The browser test (test-shinytest2.R) runs when Chrome is available.
library(testthat)
library(rewicov)

# shinytest2's AppDriver skips itself "on CRAN" unless told otherwise.
Sys.setenv(NOT_CRAN = "true")

# Resolve tests/testthat from this script's own location, so it runs from
# any working directory.
here <- local({
  f <- sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
  if (length(f)) dirname(normalizePath(f[1])) else "tests"
})
testthat::test_dir(file.path(here, "testthat"), reporter = "summary",
                   stop_on_failure = TRUE)
