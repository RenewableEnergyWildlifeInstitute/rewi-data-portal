# A fixture model artifact and landscape archetypes, built with rewicov from
# synthetic training data (a Poisson GLM stands in for glmmTMB so the fixture
# is fast and deterministic). Three species: two meet the 5-studies/3-owners
# rule, "Rare species" does not and must never appear in the app.

FIXTURE_SPECIES <- c("Odocoileus virginianus", "Sylvilagus floridanus")
FIXTURE_HIDDEN <- "Rare species"

fixture_training <- function() {
  set.seed(11)
  owners <- c("o1", "o2", "o3")
  rows <- list()
  dep <- 0
  for (s in 1:6) {
    for (k in 1:10) {
      dep <- dep + 1
      fac <- k <= 6
      for (sp in c(FIXTURE_SPECIES, FIXTURE_HIDDEN)) {
        rate <- switch(sp, "Odocoileus virginianus" = if (fac) 0.08 else 0.15,
                       "Sylvilagus floridanus" = if (fac) 0.12 else 0.06, 0.01)
        days <- 30 + k
        det <- if (sp == FIXTURE_HIDDEN) as.integer(s == 1 && k == 1) else
          stats::rpois(1, rate * days)
        rows[[length(rows) + 1]] <- data.frame(
          deployment_pk = as.character(1000 + dep), study_id = paste0("study", s),
          owner_org_id = owners[(s - 1) %% 3 + 1],
          facility_id = if (fac) paste0("fac", s) else NA_character_,
          technology = if (fac) "solar_pv" else NA_character_,
          scientific_name = sp, taxon_id = match(sp, c(FIXTURE_SPECIES, FIXTURE_HIDDEN)),
          detections = det, camera_days = days,
          panel_height_min_m = if (fac) 0.8 + (s %% 3) * 0.4 else NA_real_,
          wildlife_permeable_fence = if (fac) s %% 2 == 0 else NA,
          vegetation_mgmt = if (fac) c("mow", "graze", "none")[s %% 3 + 1] else NA,
          total_area_ha = if (fac) 20 + s * 8 else NA_real_,
          stringsAsFactors = FALSE)
      }
    }
  }
  do.call(rbind, rows)
}

fixture_landscape <- function(forest, elevation) {
  data.frame(forest_1600 = forest, agricgrass_1600 = 900 - forest,
             urban_1600 = 60, wetland_1600 = 40,
             nlcd_41_1600 = forest, nlcd_81_1600 = 900 - forest,
             nlcd_22_1600 = 60, nlcd_90_1600 = 40, elevation = elevation)
}

fixture_fit <- function(design, detections, camera_days, study_id) {
  varying <- vapply(design, function(v) length(unique(v)) > 1, logical(1))
  d <- design[, varying, drop = FALSE]
  d$y <- detections
  d$off <- log(camera_days)
  fit <- suppressWarnings(stats::glm(y ~ . - off + offset(off), data = d,
                                     family = stats::poisson()))
  beta <- stats::coef(fit)
  ok <- !is.na(beta)
  list(status = "ok", beta = beta[ok], vcov = stats::vcov(fit)[ok, ok],
       sd_study = 0.25, theta = NA_real_, aic = stats::AIC(fit), n = nrow(d),
       terms = names(beta)[ok][-1], message = "",
       formula = "detections ~ features + offset(log(camera_days))")
}

#' Build (once per R process) and save the fixture artifact; returns its path
fixture_model_path <- function() {
  path <- file.path(tempdir(), "fixture-solar-camtrap.rds")
  if (!file.exists(path)) {
    tr <- fixture_training()
    deps <- unique(tr$deployment_pk)
    set.seed(12)
    covs <- cbind(deployment_pk = deps,
                  fixture_landscape(stats::runif(length(deps), 150, 600),
                                    stats::runif(length(deps), 100, 800)))
    art <- suppressMessages(rewicov::sim_build_artifact(
      tr, covs, min_studies = 5, min_owners = 3, fit_fun = fixture_fit))
    saveRDS(art, path)
  }
  path
}

#' Archetype landscapes in the wide layout load_archetypes() returns
fixture_archetypes_path <- function() {
  path <- file.path(tempdir(), "fixture-archetypes.csv")
  if (!file.exists(path)) {
    a <- cbind(archetype = c("Forested ridge", "Open cropland", "Far outside"),
               fixture_landscape(c(500, 200, 890), c(600, 300, 4000)))
    utils::write.csv(a, path, row.names = FALSE)
  }
  path
}

#' current_model() pointed at the fixture, without a warehouse
fixture_model <- function() {
  withr::with_envvar(c(REWI_SIM_MODEL_PATH = fixture_model_path(),
                       REWI_WH_APP_URL = "", PGHOST = ""),
                     current_model())
}

fixture_y <- function(...) {
  y <- list(capacity_mw = 20, footprint_ha = 40, panel_mount = "fixed_tilt",
            panel_height_min_m = 1.2, row_spacing_m = 6, fence_type = "chain_link",
            wildlife_permeable_fence = FALSE, vegetation_cover = "turf_grass",
            vegetation_mgmt = "mow", lighting = "none")
  utils::modifyList(y, list(...))
}
