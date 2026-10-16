# Weekly: fit the R25 solar camera-trap simulation model (architecture 10.6).
#
#   docker compose --profile batch run --rm r-batch Rscript jobs/fit_sim_model.R
#
# Reads mart.sim_training_set (public data plus data whose owners opted in to
# aggregate use) joined to covariates.site_covariate, fits one negative-
# binomial GLMM per species with glmmTMB
#
#   detections ~ offset(log(camera_days)) + management + landscape + (1 | study_id)
#
# and releases a species only when its detections come from at least
# REWI_MIN_STUDIES studies of at least REWI_MIN_OWNERS owners (defaults 5 and
# 3; keep them equal to rewi.insights.min_studies / min_owners). Saves the
# artifact to $REWI_MODELS_DIR/solar_camtrap/<date>.rds and records
# sim.model_run and sim.model_species. Runs as wh_trainer.
#
# Options:
#   --dry-run   fit and report, write nothing

suppressPackageStartupMessages(library(rewicov))
local({
  src <- grep("^--file=", commandArgs(FALSE), value = TRUE)
  here <- if (length(src)) dirname(normalizePath(sub("^--file=", "", src[1]))) else "jobs"
  source(file.path(here, "_runner.R"), local = globalenv())
})

opts <- job_args(list(dry_run = FALSE))
thresholds <- sim_thresholds()

run_job("fit_sim_model", function(con) {
  job_fit_sim_model(con, models_dir = Sys.getenv("REWI_MODELS_DIR", "/models"),
                    min_studies = thresholds[["min_studies"]],
                    min_owners = thresholds[["min_owners"]],
                    dry_run = opts$dry_run)
})
