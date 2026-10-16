# Developer convenience: load rewicov from this checkout for interactive work.
#
#   source("dev/setup.R")          # from apps/spatcovext/
#
# Replaces the old src/setup.R, which sourced src/requirements.R and set a
# machine-specific OneDrive path. Packages now come from DESCRIPTION/renv.lock,
# and the only location setting is the disk cache, read from the environment.

if (!nzchar(Sys.getenv("REWICOV_CACHE_DIR"))) {
  # /cache is the container default; on a workstation keep downloads in the
  # user cache instead so they survive R restarts.
  Sys.setenv(REWICOV_CACHE_DIR = tools::R_user_dir("rewicov", "cache"))
}

pkgload::load_all(".", export_all = FALSE)

# Run the bundled covariate app from this checkout:
#   shiny::runApp("inst/app")
