# Shared test helpers (testthat sources helper-*.R before the tests).

# The converted pipeline tests call sf/terra/dplyr functions unqualified, as
# the original scripts did after sourcing extraction-logic.R (which attached
# them with library()).
suppressPackageStartupMessages({
  library(sf)
  library(dplyr)
  library(terra)
})

#' Path to a file in the repository's data/example/ directory
#'
#' data/ is not part of the installed package (.Rbuildignore), so these tests
#' run from the source tree: testthat::test_local() or the Docker test stage.
example_file <- function(name) {
  candidates <- c(
    testthat::test_path("..", "..", "data", "example", name),
    file.path(Sys.getenv("REWICOV_EXAMPLE_DIR", "/nonexistent"), name))
  hit <- candidates[file.exists(candidates)]
  if (length(hit) == 0) testthat::skip(paste("example file not found:", name))
  normalizePath(hit[1])
}

#' Skip unless live web services may be used
skip_if_no_network <- function() {
  testthat::skip_if_not(Sys.getenv("REWICOV_NETWORK_TESTS") == "true",
                        "set REWICOV_NETWORK_TESTS=true to run network tests")
}

# Keep every test's disk cache out of /cache and out of other tests' way.
Sys.setenv(REWICOV_CACHE_DIR = file.path(tempdir(), "rewicov-test-cache"))
