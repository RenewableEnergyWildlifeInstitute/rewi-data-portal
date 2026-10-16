# Synthetic training data and a glmmTMB-free fitter, shared by
# test-sim-model.R and test-jobs.R (testthat sources helper-*.R first).

# A small synthetic training set in the shape of mart.sim_training_set.
make_training <- function(n_studies = 6, owners = c("o1", "o2", "o3"),
                          species = c("Odocoileus virginianus", "Lynx rufus"),
                          seed = 1) {
  set.seed(seed)
  rows <- list()
  dep <- 0
  for (s in seq_len(n_studies)) {
    for (k in 1:8) {
      dep <- dep + 1
      facility <- k <= 5
      for (sp in species) {
        rows[[length(rows) + 1]] <- data.frame(
          deployment_pk = dep, package_id = paste0("pkg", s),
          study_id = paste0("study", s),
          owner_org_id = owners[(s - 1) %% length(owners) + 1],
          facility_id = if (facility) paste0("fac", s) else NA_character_,
          technology = if (facility) "solar_pv" else NA_character_,
          scientific_name = sp, taxon_id = match(sp, species),
          detections = stats::rpois(1, if (facility) 3 else 6),
          camera_days = 30 + k,
          panel_height_min_m = if (facility) 1 + (s %% 3) * 0.5 else NA_real_,
          wildlife_permeable_fence = if (facility) s %% 2 == 0 else NA,
          vegetation_mgmt = if (facility) c("mow", "graze", "none")[s %% 3 + 1] else NA,
          total_area_ha = if (facility) 20 + s * 5 else NA_real_,
          stringsAsFactors = FALSE)
      }
    }
  }
  dplyr::bind_rows(rows)
}

make_covariates <- function(training, seed = 2) {
  set.seed(seed)
  deps <- unique(training$deployment_pk)
  forest <- stats::runif(length(deps), 50, 400)
  data.frame(deployment_pk = deps,
             forest_1600 = forest, agricgrass_1600 = 800 - forest,
             urban_1600 = 50, wetland_1600 = 30,
             nlcd_41_1600 = forest, nlcd_82_1600 = 800 - forest,
             nlcd_21_1600 = 50, nlcd_90_1600 = 30,
             elevation = stats::runif(length(deps), 200, 900))
}

# A fitter that needs no glmmTMB: Poisson GLM, no random effect.
fake_fit <- function(design, detections, camera_days, study_id) {
  varying <- vapply(design, function(v) length(unique(v)) > 1, logical(1))
  d <- design[, varying, drop = FALSE]
  d$y <- detections
  d$off <- log(camera_days)
  fit <- stats::glm(y ~ . - off + offset(off), data = d, family = stats::poisson())
  beta <- stats::coef(fit)
  ok <- !is.na(beta)
  list(status = "ok", beta = beta[ok], vcov = stats::vcov(fit)[ok, ok],
       sd_study = 0.3, theta = NA_real_, aic = stats::AIC(fit),
       n = nrow(d), terms = names(beta)[ok][-1], message = "")
}
