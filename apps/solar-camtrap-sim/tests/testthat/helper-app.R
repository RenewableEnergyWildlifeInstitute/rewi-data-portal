# Source the app's R/ files (as shiny::runApp() does) into the test env.
suppressPackageStartupMessages({
  library(shiny)
  library(rewicov)
})

app_dir <- normalizePath(testthat::test_path("..", ".."))
for (f in sort(list.files(file.path(app_dir, "R"), pattern = "\\.R$",
                          full.names = TRUE))) {
  source(f, local = TRUE)
}

# Keep every test away from /cache, /models and any real warehouse.
Sys.setenv(REWICOV_CACHE_DIR = file.path(tempdir(), "sim-test-cache"),
           REWI_WH_APP_URL = "", PGHOST = "",
           REWI_MODELS_DIR = file.path(tempdir(), "sim-test-models"))
