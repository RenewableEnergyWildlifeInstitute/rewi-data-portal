# The app starts as it does in the container (plain shiny::runApp) with the
# fixture model, answers /healthz and serves the page. No browser needed;
# test-shinytest2.R drives a real browser when Chrome is available.

free_port <- function() {
  for (i in 1:20) {
    p <- sample(20000:40000, 1)
    ok <- tryCatch({
      s <- serverSocket(p)
      close(s)
      TRUE
    }, error = function(e) FALSE)
    if (ok) return(p)
  }
  stop("no free port")
}

http_get <- function(url) {
  con <- url(url)
  on.exit(close(con))
  paste(readLines(con, warn = FALSE), collapse = "\n")
}

test_that("the app starts, answers /healthz and serves the themed page", {
  skip_if_not_installed("callr")
  port <- free_port()
  proc <- callr::r_bg(function(app_dir, port, model, arche) {
    Sys.setenv(REWI_SIM_MODEL_PATH = model, REWI_SIM_ARCHETYPES_PATH = arche,
               REWI_WH_APP_URL = "", PGHOST = "")
    shiny::runApp(app_dir, host = "127.0.0.1", port = port, launch.browser = FALSE)
  }, args = list(app_dir, port, fixture_model_path(), fixture_archetypes_path()),
  supervise = TRUE)
  on.exit(proc$kill(), add = TRUE)

  base <- sprintf("http://127.0.0.1:%d", port)
  health <- NULL
  for (i in 1:120) {
    health <- tryCatch(suppressWarnings(http_get(paste0(base, "/healthz"))),
                       error = function(e) NULL)
    if (!is.null(health) || !proc$is_alive()) break
    Sys.sleep(0.5)
  }
  if (is.null(health)) fail(paste("app did not start:", proc$read_all_error()))
  expect_identical(health, "ok")

  page <- http_get(paste0(base, "/"))
  expect_match(page, "Solar facility camera-trap simulator", fixed = TRUE)
  expect_match(page, "/rewi/tokens.css", fixed = TRUE)
  expect_match(page, "Region (X)", fixed = TRUE)
  expect_match(page, "Build and management (Y)", fixed = TRUE)
  expect_match(page, "Landscape (Z)", fixed = TRUE)
  expect_false(grepl("#005f73", page, fixed = TRUE))
})
