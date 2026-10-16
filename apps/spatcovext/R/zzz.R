# Package-level state and load hooks.
#
# Before rewicov was a package, extraction-logic.R kept lazily-filled caches in
# top-level variables and updated them with `<<-`. A package namespace is
# locked once loaded, so those caches now live in one mutable environment.

# Session caches: country_boundaries, coastline, great_lakes,
# nhdplus_flowline_layer_id. Never persisted; the disk cache is separate.
.rewicov_state <- new.env(parent = emptyenv())

.onLoad <- function(libname, pkgname) {
  # s2 enforces strict validity on geographic-CRS geometries and refuses to
  # repair self-intersecting polygons, which makes st_make_valid() fail before
  # it can do its job. GEOS (used when s2 is off) is permissive. This used to
  # run when extraction-logic.R was sourced; it is session-wide either way.
  suppressMessages(sf::sf_use_s2(FALSE))
  invisible()
}

#' Root of the rewicov disk cache
#'
#' `REWICOV_CACHE_DIR` (default `/cache`, the `r_cache` volume shared by the
#' Shiny apps and the r-batch jobs). When that directory cannot be created or
#' written -- typically a developer machine without `/cache` -- the cache falls
#' back to a per-session directory under [tempdir()], which is what the app
#' used before, so nothing breaks; it just stops persisting.
#'
#' @return character path to an existing, writable directory
#' @export
rewicov_cache_root <- function() {
  root <- Sys.getenv("REWICOV_CACHE_DIR", "/cache")
  if (!nzchar(root)) root <- "/cache"
  if (.dir_writable(root)) return(root)
  fallback <- file.path(tempdir(), "rewicov_cache")
  if (!isTRUE(.rewicov_state$warned_cache_fallback)) {
    log_msg("Cache dir '", root, "' is not writable; using session cache ",
            fallback, " instead (set REWICOV_CACHE_DIR to persist downloads).")
    .rewicov_state$warned_cache_fallback <- TRUE
  }
  dir.create(fallback, showWarnings = FALSE, recursive = TRUE)
  fallback
}

#' A named subdirectory of the rewicov disk cache, created on demand
#'
#' @param subdir character subdirectory name, e.g. "rasters", "ref",
#'   "site_covariates"
#' @return character path to the (created) directory
#' @export
rewicov_cache_dir <- function(subdir = NULL) {
  d <- rewicov_cache_root()
  if (!is.null(subdir) && nzchar(subdir)) d <- file.path(d, subdir)
  dir.create(d, showWarnings = FALSE, recursive = TRUE)
  d
}

#' Can this process create and write files in `path`?
#'
#' file.access() alone is not enough: it reports on the directory's mode bits,
#' not on read-only mounts, so this probes with a real file.
#' @noRd
.dir_writable <- function(path) {
  if (!dir.exists(path)) {
    ok <- tryCatch(dir.create(path, showWarnings = FALSE, recursive = TRUE),
                   error = function(e) FALSE)
    if (!isTRUE(ok)) return(FALSE)
  }
  probe <- file.path(path, paste0(".rewicov_probe_", Sys.getpid()))
  ok <- tryCatch({
    writeLines("", probe)
    TRUE
  }, error = function(e) FALSE, warning = function(w) FALSE)
  if (file.exists(probe)) unlink(probe)
  ok
}
