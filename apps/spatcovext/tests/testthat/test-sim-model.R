# The R25 simulation model: release rule, extrapolation flag, design and
# prediction. Model fitting with glmmTMB runs when glmmTMB is installed (it
# is in the jobs image); everything else is pure R.

test_that("the release rule needs both thresholds", {
  expect_identical(sim_release_rule(5, 3, 5, 3), TRUE)
  expect_identical(sim_release_rule(4, 3, 5, 3), FALSE)
  expect_identical(sim_release_rule(9, 2, 5, 3), FALSE)
  expect_identical(sim_release_rule(c(5, NA, 6), c(3, 3, NA), 5, 3),
                   c(TRUE, FALSE, FALSE))
})

test_that("the release thresholds come from REWI_MIN_STUDIES/REWI_MIN_OWNERS", {
  withr::local_envvar(REWI_MIN_STUDIES = "", REWI_MIN_OWNERS = "")
  expect_identical(sim_thresholds(), c(min_studies = 5L, min_owners = 3L))
  withr::local_envvar(REWI_MIN_STUDIES = "7", REWI_MIN_OWNERS = "4")
  expect_identical(sim_thresholds(), c(min_studies = 7L, min_owners = 4L))
  expect_false(sim_release_rule(6, 4))
  expect_true(sim_release_rule(7, 4))
  withr::local_envvar(REWI_MIN_STUDIES = "zero")
  expect_identical(sim_thresholds()[["min_studies"]], 5L)
})

test_that("species support counts only studies and owners that detected it", {
  dets <- data.frame(deployment_pk = 1:6, scientific_name = "A",
                     detections = c(2, 0, 1, 0, 3, 1))
  deps <- data.frame(deployment_pk = 1:6,
                     study_id = c("s1", "s2", "s3", "s4", "s5", "s5"),
                     owner_org_id = c("o1", "o2", "o1", "o3", "o2", "o2"))
  sup <- sim_species_support(dets, deps)
  expect_identical(sup$n_studies, 3L)   # s1, s3, s5 (s2, s4 saw nothing)
  expect_identical(sup$n_owners, 2L)    # o1, o2
  expect_identical(sup$n_deployments, 4L)
})

test_that("an under-supported species is never fitted or released", {
  tr <- make_training(n_studies = 6)
  # "Rare" is only detected in two studies of one owner.
  rare <- tr[tr$scientific_name == "Lynx rufus", ]
  rare$scientific_name <- "Rare species"
  rare$detections <- ifelse(rare$study_id %in% c("study1", "study4"), 1, 0)
  tr <- rbind(tr, rare)
  fitted <- character(0)
  counting_fit <- function(design, detections, camera_days, study_id) {
    fitted <<- c(fitted, "x")
    fake_fit(design, detections, camera_days, study_id)
  }
  art <- sim_build_artifact(tr, make_covariates(tr), min_studies = 5,
                            min_owners = 3, fit_fun = counting_fit)
  sp <- art$species
  expect_false(sp$released[sp$scientific_name == "Rare species"])
  expect_identical(sp$fit_status[sp$scientific_name == "Rare species"],
                   "below_threshold")
  expect_length(fitted, 2)  # only the two well-supported species
  expect_setequal(sim_released_species(art),
                  c("Lynx rufus", "Odocoileus virginianus"))
  # The database has the final word: unreleased there means hidden here.
  expect_identical(sim_released_species(art, db_released = "Lynx rufus"),
                   "Lynx rufus")
  expect_identical(art$training$n_studies, 6L)
  expect_identical(art$training$n_owners, 3L)
})

test_that("a failed or non-converged fit is not released", {
  tr <- make_training()
  failing <- function(...) list(status = "failed", message = "boom")
  art <- sim_build_artifact(tr, make_covariates(tr), 5, 3, fit_fun = failing)
  expect_false(any(art$species$released))
  expect_length(sim_released_species(art), 0)
})

test_that("the design encodes 'no facility' as all facility terms zero", {
  spec <- list(veg_levels = c("mow", "graze", "herbicide", "pollinator"),
               panel_height_center = 1.5, log_area_center = log(30),
               landscape_terms = sim_landscape_terms(1600))
  df <- data.frame(facility = c(1L, 0L), vegetation_mgmt = c("graze", "graze"),
                   wildlife_permeable_fence = c(TRUE, TRUE),
                   panel_height_min_m = c(2, 2), total_area_ha = c(30, 30),
                   forest_1600 = 100, agricgrass_1600 = 300, urban_1600 = 0,
                   wetland_1600 = 0, nlcd_41_1600 = 100, nlcd_82_1600 = 300,
                   elevation = 1000)
  d <- sim_design_frame(df, spec)
  expect_identical(d$facility, c(1L, 0L))
  expect_identical(d$veg_graze, c(1L, 0L))
  expect_identical(d$veg_mow, c(0L, 0L))
  expect_identical(d$fence_permeable, c(1L, 0L))
  expect_equal(d$panel_height_c, c(0.5, 0))
  expect_equal(d$log_area_c, c(0, 0))
  expect_equal(d$p_forest_1600, c(0.25, 0.25))
  expect_equal(d$elev_km, c(1, 1))
})

test_that("the extrapolation flag fires outside the training cloud only", {
  set.seed(3)
  train <- data.frame(a = stats::rnorm(500), b = stats::rnorm(500))
  train$c <- train$a + train$b  # exactly collinear: needs the pseudo-inverse
  ref <- sim_extrapolation_reference(train)
  expect_equal(ref$quantile, 0.95)
  expect_equal(mean(sim_mahalanobis(train, ref$center, ref$cov) > ref$threshold),
               0.05, tolerance = 0.01)

  inside <- data.frame(a = 0.1, b = -0.2, c = -0.1)
  outside <- data.frame(a = 6, b = 6, c = 12)
  flags <- sim_extrapolation_flag(ref, rbind(inside, outside))
  expect_identical(flags$extrapolating, c(FALSE, TRUE))
  expect_true(all(flags$threshold == ref$threshold))

  # Distances are the textbook Mahalanobis on a well-conditioned case.
  x <- matrix(c(1, 2), 1)
  expect_equal(sim_mahalanobis(x, c(0, 0), diag(c(1, 4))), 1 + 1)
})

test_that("predictions are per 100 camera-days with 80% intervals", {
  tr <- make_training()
  art <- sim_build_artifact(tr, make_covariates(tr), 5, 3, fit_fun = fake_fit)
  base <- data.frame(vegetation_mgmt = "mow", wildlife_permeable_fence = FALSE,
                     panel_height_min_m = 1.5, total_area_ha = 40,
                     forest_1600 = 200, agricgrass_1600 = 600, urban_1600 = 50,
                     wetland_1600 = 30, nlcd_41_1600 = 200, nlcd_82_1600 = 600,
                     nlcd_21_1600 = 50, nlcd_90_1600 = 30, elevation = 500)
  scen <- sim_comparison_scenarios(base)
  expect_identical(scen$scenario[1:2], c("Your design", "No facility"))
  expect_true("Vegetation: graze" %in% scen$scenario)
  expect_false("Vegetation: mow" %in% scen$scenario)
  expect_true("Fence: wildlife-permeable" %in% scen$scenario)

  pred <- sim_predict(art, scen)
  expect_setequal(unique(pred$scientific_name),
                  c("Lynx rufus", "Odocoileus virginianus"))
  expect_true(all(pred$lower < pred$rate_per_100 & pred$rate_per_100 < pred$upper))

  # Check one value by hand: exp(x'b + log 100), interval with sd_study.
  f <- art$fits[["Lynx rufus"]]
  x <- sim_design_frame(scen[1, ], art$design)
  cols <- setdiff(names(f$beta), "(Intercept)")
  xv <- c(1, unlist(x[1, cols]))
  eta <- sum(xv * f$beta) + log(100)
  se <- sqrt(drop(t(xv) %*% f$vcov %*% xv) + 0.3^2)
  got <- pred[pred$scientific_name == "Lynx rufus" & pred$scenario == "Your design", ]
  expect_equal(got$rate_per_100, exp(eta))
  expect_equal(got$lower, exp(eta - stats::qnorm(0.9) * se))
  expect_equal(got$upper, exp(eta + stats::qnorm(0.9) * se))

  # The artifact carries what the app needs for the extrapolation flag.
  d <- sim_design_frame(scen[1, ], art$design)
  expect_false(is.na(sim_extrapolation_flag(art$extrapolation, d)$extrapolating))
})

test_that("glmmTMB fits a negative-binomial GLMM with a study effect", {
  skip_if_not_installed("glmmTMB")
  set.seed(4)
  n <- 240
  study <- rep(paste0("s", 1:8), each = n / 8)
  x <- stats::rnorm(n)
  re <- stats::rnorm(8, sd = 0.4)[as.integer(factor(study))]
  days <- stats::runif(n, 20, 60)
  mu <- exp(log(days) - 2 + 0.6 * x + re)
  y <- stats::rnbinom(n, mu = mu, size = 2)
  fit <- sim_fit_species(data.frame(x = x, const = 1), y, days, study)
  expect_identical(fit$status, "ok")
  expect_identical(fit$terms, "x")       # the constant column was dropped
  expect_equal(unname(fit$beta[["x"]]), 0.6, tolerance = 0.15)
  expect_gt(fit$sd_study, 0)
  expect_true(all(is.finite(fit$vcov)))
})

test_that("aliased landscape shares are screened out before fitting", {
  # Shares of the land-cover classes present sum to one, so the last one is
  # a linear combination of the intercept and the others.
  set.seed(7)
  n <- 50
  forest <- stats::runif(n, 0, 0.6)
  crop <- stats::runif(n, 0, 0.3)
  design <- data.frame(facility = rep(0:1, length.out = n), p_forest = forest,
                       p_crop = crop, p_other = 1 - forest - crop,
                       twice_forest = 2 * forest, const = 3)
  terms <- sim_independent_terms(design, c("facility", "p_forest", "p_crop",
                                           "p_other", "twice_forest"))
  expect_identical(terms, c("facility", "p_forest", "p_crop"))
  expect_identical(sim_independent_terms(design, character(0)), character(0))
})

test_that("a rank-deficient design still fits and keeps a full covariance", {
  skip_if_not_installed("glmmTMB")
  set.seed(5)
  n <- 240
  study <- rep(paste0("s", 1:8), each = n / 8)
  forest <- stats::runif(n, 0, 0.7)
  days <- stats::runif(n, 20, 60)
  y <- stats::rnbinom(n, mu = exp(log(days) - 2 + 1.2 * forest), size = 2)
  design <- data.frame(p_forest = forest, p_open = 1 - forest)
  fit <- sim_fit_species(design, y, days, study)
  expect_identical(fit$status, "ok")
  expect_identical(fit$terms, "p_forest")
  expect_identical(fit$aliased, "p_open")
  expect_identical(names(fit$beta), c("(Intercept)", "p_forest"))
  expect_identical(dim(fit$vcov), c(2L, 2L))
  expect_true(all(is.finite(fit$vcov)))
})

test_that("a species without overdispersion is refitted as Poisson", {
  skip_if_not_installed("glmmTMB")
  set.seed(11)
  n <- 300
  study <- rep(paste0("s", 1:10), each = n / 10)
  x <- stats::rnorm(n)
  days <- stats::runif(n, 20, 60)
  y <- stats::rpois(n, exp(log(days) - 1.5 + 0.4 * x))
  fit <- sim_fit_species(data.frame(x = x), y, days, study)
  expect_identical(fit$status, "ok")
  expect_true(fit$family %in% c("nbinom2", "poisson"))
  if (identical(fit$family, "poisson")) {
    expect_match(fit$message, "fitted as Poisson")
    expect_identical(fit$theta, Inf)
  }
  expect_equal(unname(fit$beta[["x"]]), 0.4, tolerance = 0.1)
})

test_that("the Poisson refit happens only when the NB size diverges", {
  skip_if_not_installed("glmmTMB")
  calls <- character(0)
  fake <- function(theta) {
    function(form, dat, family) {
      calls <<- c(calls, family)
      if (family == "nbinom2") {
        list(status = "not_converged", message = "convergence=1, pdHess=TRUE",
             family = family, theta = theta, aliased = character(0))
      } else {
        list(status = "ok", message = "", family = family, theta = Inf,
             beta = c(`(Intercept)` = -1, x = 0.5), aliased = character(0))
      }
    }
  }
  design <- data.frame(x = c(1, 2, 3, 4))
  local_mocked_bindings(.fit_glmm = fake(1e9))
  fit <- sim_fit_species(design, c(1, 2, 3, 4), rep(30, 4), rep("s", 4))
  expect_identical(calls, c("nbinom2", "poisson"))
  expect_identical(fit$status, "ok")
  expect_identical(fit$family, "poisson")
  expect_match(fit$message, "no overdispersion")

  calls <- character(0)
  local_mocked_bindings(.fit_glmm = fake(3))
  fit <- sim_fit_species(design, c(1, 2, 3, 4), rep(30, 4), rep("s", 4))
  expect_identical(calls, "nbinom2")
  expect_identical(fit$status, "not_converged")
})
