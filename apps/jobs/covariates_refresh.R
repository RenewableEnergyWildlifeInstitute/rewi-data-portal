# Nightly: landscape covariates for new training sites (architecture.md 10.6).
#
#   docker compose --profile batch run --rm r-batch Rscript jobs/covariates_refresh.R
#
# Finds solar facilities and control deployments in mart.sim_training_set
# (plus the archetypes in archetypes.csv) that have no rows in
# covariates.site_covariate, computes them with rewicov::site_covariates()
# (NLCD land cover, 3DEP terrain, NHD water, CHELSA climate, regions) and
# inserts them. Runs as wh_trainer (REWI_WH_TRAINER_URL).
#
# Options:
#   --max-sites=N     compute at most N sites this run (first run on a big
#                     backlog; the rest follow on later nights)
#   --chunk-size=N    sites per extraction call and per insert transaction
#                     (default 25)
#   --nlcd-year=YYYY  NLCD year; must equal the app's REWI_SIM_NLCD_YEAR
#   --no-archetypes   skip the archetype landscapes
#
# Environment: REWI_WH_TRAINER_URL, REWICOV_CACHE_DIR (/cache, shared with the
# app), REWI_SIM_NLCD_YEAR (default 2021), REWI_SIM_ARCHETYPES (CSV path,
# default archetypes.csv next to this script), REWI_SIM_CONTROL_FOOTPRINT_HA
# (footprint around control cameras, default 40 ha; changing it only affects
# sites computed afterwards).

suppressPackageStartupMessages(library(rewicov))
local({
  src <- grep("^--file=", commandArgs(FALSE), value = TRUE)
  here <- if (length(src)) dirname(normalizePath(sub("^--file=", "", src[1]))) else "jobs"
  source(file.path(here, "_runner.R"), local = globalenv())
})

opts <- job_args(list(max_sites = Inf, chunk_size = 25,
                      nlcd_year = env_int("REWI_SIM_NLCD_YEAR", 2021L),
                      no_archetypes = FALSE))
archetypes <- if (opts$no_archetypes) NULL else
  Sys.getenv("REWI_SIM_ARCHETYPES", file.path(job_dir(), "archetypes.csv"))

run_job("covariates_refresh", function(con) {
  job_covariates_refresh(con, nlcd_year = as.integer(opts$nlcd_year),
                         archetypes_path = archetypes,
                         chunk_size = as.integer(opts$chunk_size),
                         max_sites = opts$max_sites,
                         control_footprint_ha = env_int("REWI_SIM_CONTROL_FOOTPRINT_HA", 40L))
})
