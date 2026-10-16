# ---------------------------------------------------------------------------
# R25 solar camera-trap simulation model (architecture.md 10.6)
# ---------------------------------------------------------------------------
#
# The model is fitted weekly by apps/jobs/fit_sim_model.R (r-batch, role
# wh_trainer) and used by the Shiny app apps/solar-camtrap-sim (role wh_app).
# Everything that turns raw inputs into model features lives here, in one
# place, so the two can never drift apart: the job and the app both build the
# design with sim_design_frame() from the spec stored in the artifact.
#
# The artifact is a plain list saved as RDS. It carries, per species, the
# fixed-effect coefficients, their covariance and the between-study standard
# deviation -- not the glmmTMB fit object -- so the app predicts with matrix
# algebra and does not need glmmTMB, and an artifact keeps working across
# package upgrades.
#
# Disclosure control: a species is fitted, and later shown, only when its
# detections come from at least REWI_MIN_STUDIES studies of at least
# REWI_MIN_OWNERS owners (defaults 5 and 3, the rewi.insights.min_* values).

SIM_ARTIFACT_VERSION <- 1L

#' Vocabulary for the simulation's build-and-management ("Y") inputs
#'
#' Shared with facility.characteristics and operations.schedule. Only some of
#' these enter the model (see [sim_design_frame()]); the rest are recorded with
#' each scenario and shown on the model card as not yet used.
#'
#' @return named list of character vectors
#' @export
sim_vocabulary <- function() {
  list(
    panel_mount = c("fixed_tilt", "single_axis_tracker", "dual_axis_tracker",
                    "other"),
    fence_type = c("none", "chain_link", "woven_wire", "agricultural",
                   "wildlife_friendly", "other"),
    vegetation_cover = c("bare_gravel", "turf_grass", "native_grassland",
                         "pollinator_habitat", "cropland", "other"),
    vegetation_mgmt = c("none", "mow", "graze", "herbicide", "pollinator"),
    lighting = c("none", "motion_activated", "dusk_to_dawn", "other")
  )
}

#' Disclosure thresholds from the environment
#'
#' `REWI_MIN_STUDIES` and `REWI_MIN_OWNERS` must match the CKAN settings
#' `rewi.insights.min_studies` / `rewi.insights.min_owners` (default 5 and 3),
#' so a species appears in the app exactly when it would in the dashboards.
#'
#' @return named integer vector c(min_studies, min_owners)
#' @export
sim_thresholds <- function() {
  read_int <- function(name, default) {
    v <- suppressWarnings(as.integer(Sys.getenv(name, as.character(default))))
    if (is.na(v) || v < 1L) default else v
  }
  c(min_studies = read_int("REWI_MIN_STUDIES", 5L),
    min_owners = read_int("REWI_MIN_OWNERS", 3L))
}

#' The 5-studies / 3-owners release rule
#'
#' A "study" is a research project, or the dataset when it has none (that is
#' what `study_id` in mart.sim_training_set holds).
#'
#' @param n_studies,n_owners integer counts (vectorised)
#' @param min_studies,min_owners thresholds; default from [sim_thresholds()]
#' @return logical; NA counts are never released
#' @export
sim_release_rule <- function(n_studies, n_owners,
                             min_studies = sim_thresholds()[["min_studies"]],
                             min_owners = sim_thresholds()[["min_owners"]]) {
  ok <- !is.na(n_studies) & !is.na(n_owners) &
    n_studies >= min_studies & n_owners >= min_owners
  as.logical(ok)
}

#' Per-species support: the studies and owners that detected each species
#'
#' Only deployments where the species was detected count. A zero contributes
#' nothing that could identify an owner's data, and counting zeros would let
#' a single owner's detections pass the rule on the back of other owners'
#' empty cameras.
#'
#' @param detections data.frame(deployment_pk, scientific_name, detections)
#' @param deployments data.frame(deployment_pk, study_id, owner_org_id)
#' @return data.frame(scientific_name, n_studies, n_owners, n_deployments,
#'   n_detections)
#' @export
sim_species_support <- function(detections, deployments) {
  pos <- detections[!is.na(detections$detections) & detections$detections > 0,
                    c("deployment_pk", "scientific_name", "detections")]
  pos <- merge(pos, deployments[, c("deployment_pk", "study_id", "owner_org_id")],
               by = "deployment_pk")
  if (nrow(pos) == 0) {
    return(data.frame(scientific_name = character(0), n_studies = integer(0),
                      n_owners = integer(0), n_deployments = integer(0),
                      n_detections = numeric(0)))
  }
  out <- dplyr::summarise(
    dplyr::group_by(pos, .data$scientific_name),
    n_studies = dplyr::n_distinct(.data$study_id),
    n_owners = dplyr::n_distinct(.data$owner_org_id),
    n_deployments = dplyr::n_distinct(.data$deployment_pk),
    n_detections = sum(.data$detections),
    .groups = "drop")
  as.data.frame(out)
}

#' Deployment and facility keys as text
#'
#' The warehouse keys are bigint/uuid. Doubles would print 100000 as "1e+05"
#' and fail to match the same key read as text, so every join on a key goes
#' through this.
#' @noRd
.as_key <- function(x) {
  if (is.numeric(x)) format(x, scientific = FALSE, trim = TRUE) else as.character(x)
}

#' Role of a training deployment in the solar simulation
#'
#' "facility" for a deployment matched to a solar PV facility; "control" for
#' one with no facility or at a reference site; NA (not used) for other
#' technologies (wind, storage, transmission...). The covariate job and the
#' model fit both classify with this, so they agree on which landscape each
#' deployment gets (the facility's footprint, or the camera's own point).
#'
#' @param facility_id facility ids (NA when unmatched)
#' @param technology facility technology
#' @return character vector of "facility", "control" or NA
#' @export
sim_site_role <- function(facility_id, technology) {
  ifelse(!is.na(facility_id) & technology %in% "solar_pv", "facility",
         ifelse(is.na(facility_id) | technology %in% "reference_site",
                "control", NA_character_))
}

#' Split mart.sim_training_set into deployments and a complete detection table
#'
#' The mart has one row per deployment x species. Species not listed for a
#' deployment were not detected there (camera traps record every species), so
#' the detection table is completed with zeros. Only solar facilities and
#' sites with no facility (controls) are kept: this is the solar simulator.
#'
#' @param training data.frame read from mart.sim_training_set
#' @return list(deployments, detections, species)
#' @export
sim_prepare_training <- function(training) {
  training <- as.data.frame(training)
  if ("deployment_pk" %in% names(training)) {
    training$deployment_pk <- .as_key(training$deployment_pk)
  }
  required <- c("deployment_pk", "study_id", "owner_org_id", "facility_id",
                "technology", "scientific_name", "detections", "camera_days")
  missing <- setdiff(required, names(training))
  if (length(missing) > 0) {
    stop("training set lacks column(s): ", paste(missing, collapse = ", "))
  }
  role <- sim_site_role(training$facility_id, training$technology)
  training <- training[!is.na(role), , drop = FALSE]
  role <- role[!is.na(role)]
  keep <- !is.na(training$camera_days) & training$camera_days > 0
  training <- training[keep, , drop = FALSE]
  training$facility <- as.integer(role[keep] == "facility")

  dep_cols <- setdiff(names(training),
                      c("scientific_name", "taxon_id", "detections"))
  deployments <- training[!duplicated(training$deployment_pk), dep_cols,
                          drop = FALSE]

  obs <- training[!is.na(training$scientific_name),
                  c("deployment_pk", "scientific_name", "detections")]
  obs$detections[is.na(obs$detections)] <- 0
  obs <- stats::aggregate(detections ~ deployment_pk + scientific_name,
                          data = obs, FUN = sum)
  species <- training[!is.na(training$scientific_name),
                      intersect(c("scientific_name", "taxon_id"), names(training)),
                      drop = FALSE]
  species <- species[!duplicated(species$scientific_name), , drop = FALSE]
  if (!"taxon_id" %in% names(species)) species$taxon_id <- NA

  grid <- expand.grid(deployment_pk = deployments$deployment_pk,
                      scientific_name = species$scientific_name,
                      stringsAsFactors = FALSE)
  detections <- merge(grid, obs, by = c("deployment_pk", "scientific_name"),
                      all.x = TRUE)
  detections$detections[is.na(detections$detections)] <- 0
  list(deployments = deployments, detections = detections,
       species = species[order(species$scientific_name), , drop = FALSE])
}

# ---------------------------------------------------------------------------
# Design (feature construction)
# ---------------------------------------------------------------------------

#' Default landscape terms: land-cover shares around the footprint, elevation
#'
#' Each term is data, not code, so it can be stored in the artifact: a
#' `share` is the hectares of an NLCD aggregate within `scale_m` divided by the
#' classified hectares at that scale; a `column` is a covariate times
#' `multiplier`.
#'
#' @param scale_m buffer scale for the land-cover shares
#' @return list of term definitions
#' @export
sim_landscape_terms <- function(scale_m = 1600) {
  share <- function(agg) {
    list(name = paste0("p_", agg, "_", scale_m), type = "share",
         numerator = paste0(agg, "_", scale_m), scale_m = scale_m)
  }
  list(share("forest"), share("agricgrass"), share("urban"), share("wetland"),
       list(name = "elev_km", type = "column", column = "elevation",
            multiplier = 0.001))
}

#' Compute the landscape terms from site_covariates()-style columns
#' @noRd
.landscape_values <- function(df, terms) {
  out <- data.frame(row.names = seq_len(nrow(df)))
  for (t in terms) {
    if (t$type == "share") {
      class_cols <- grep(paste0("^nlcd_[0-9]+_", t$scale_m, "$"), names(df),
                         value = TRUE)
      num <- if (t$numerator %in% names(df)) as.numeric(df[[t$numerator]]) else
        rep(NA_real_, nrow(df))
      den <- if (length(class_cols) > 0) {
        rowSums(as.matrix(df[, class_cols, drop = FALSE]))
      } else rep(NA_real_, nrow(df))
      v <- ifelse(!is.na(den) & den > 0, num / den, NA_real_)
    } else {
      v <- if (t$column %in% names(df)) as.numeric(df[[t$column]]) * t$multiplier else
        rep(NA_real_, nrow(df))
    }
    out[[t$name]] <- v
  }
  out
}

#' Build the design spec from training deployments
#'
#' Records the centring constants (facility means of panel height and log
#' footprint area) and which landscape terms have enough data, so prediction
#' reproduces training exactly.
#'
#' @param deployments deployment table with management and landscape columns
#' @param landscape_terms from [sim_landscape_terms()]
#' @param max_missing drop a landscape term missing for more than this share
#'   of deployments
#' @return list (the design spec)
#' @export
sim_design_spec <- function(deployments, landscape_terms = sim_landscape_terms(),
                            max_missing = 0.2) {
  fac <- deployments[deployments$facility == 1L, , drop = FALSE]
  mean_or <- function(x, default) {
    m <- mean(x, na.rm = TRUE)
    if (is.finite(m)) m else default
  }
  land <- .landscape_values(deployments, landscape_terms)
  keep <- vapply(names(land), function(nm) {
    mean(is.na(land[[nm]])) <= max_missing
  }, logical(1))
  list(
    version = SIM_ARTIFACT_VERSION,
    veg_levels = c("mow", "graze", "herbicide", "pollinator"),
    panel_height_center = mean_or(as.numeric(fac$panel_height_min_m), 1),
    log_area_center = mean_or(log(as.numeric(fac$total_area_ha)), log(20)),
    landscape_terms = landscape_terms[keep],
    dropped_landscape_terms = names(land)[!keep]
  )
}

#' Model features for deployments (training) or scenarios (prediction)
#'
#' Management terms are zero for sites without a facility, so "no facility"
#' is simply every facility term at zero and no management level is
#' collinear with the facility indicator:
#'
#' * `facility` 1 for a solar facility;
#' * `veg_mow`, `veg_graze`, `veg_herbicide`, `veg_pollinator`: vegetation
#'   management inside the facility (baseline "none" or unknown);
#' * `fence_permeable`: wildlife-permeable fence;
#' * `panel_height_c`: minimum panel height (m), centred on the training mean;
#' * `log_area_c`: log footprint (ha), centred;
#' * the landscape terms of the spec.
#'
#' Unknown management values in training count as the baseline / the mean.
#'
#' @param df data.frame with `facility` (0/1), `vegetation_mgmt`,
#'   `wildlife_permeable_fence`, `panel_height_min_m`, `total_area_ha` and the
#'   site_covariates() columns the landscape terms need
#' @param spec from [sim_design_spec()]
#' @return numeric data.frame, one row per input row
#' @export
sim_design_frame <- function(df, spec) {
  df <- as.data.frame(df)
  n <- nrow(df)
  col <- function(nm, default = NA) if (nm %in% names(df)) df[[nm]] else rep(default, n)
  facility <- as.integer(col("facility", 0L))
  facility[is.na(facility)] <- 0L
  veg <- as.character(col("vegetation_mgmt"))
  fence <- as.logical(col("wildlife_permeable_fence"))
  height <- as.numeric(col("panel_height_min_m"))
  area <- as.numeric(col("total_area_ha"))

  out <- data.frame(facility = facility)
  for (lv in spec$veg_levels) {
    out[[paste0("veg_", lv)]] <- facility * as.integer(!is.na(veg) & veg == lv)
  }
  out$fence_permeable <- facility * as.integer(!is.na(fence) & fence)
  out$panel_height_c <- facility *
    ifelse(is.na(height), 0, height - spec$panel_height_center)
  out$log_area_c <- facility *
    ifelse(is.na(area) | area <= 0, 0, log(pmax(area, 1e-6)) - spec$log_area_center)
  land <- .landscape_values(df, spec$landscape_terms)
  if (ncol(land) > 0) out <- cbind(out, land)
  out
}

# ---------------------------------------------------------------------------
# Extrapolation (Mahalanobis distance to the training data)
# ---------------------------------------------------------------------------

#' Moore-Penrose pseudo-inverse via SVD
#'
#' Training designs often have near-collinear columns (land-cover shares sum to
#' about one), so a plain solve() of the covariance would fail.
#' @noRd
.pinv <- function(m, tol = 1e-8) {
  s <- svd(m)
  keep <- s$d > tol * max(s$d)
  if (!any(keep)) return(matrix(0, ncol(m), nrow(m)))
  s$v[, keep, drop = FALSE] %*% (t(s$u[, keep, drop = FALSE]) / s$d[keep])
}

#' Squared Mahalanobis distance of rows of `x` from `center`
#'
#' @param x numeric matrix or data.frame
#' @param center numeric vector
#' @param cov covariance matrix
#' @return numeric vector
#' @export
sim_mahalanobis <- function(x, center, cov) {
  x <- as.matrix(x)
  d <- sweep(x, 2, center)
  inv <- .pinv(as.matrix(cov))
  rowSums((d %*% inv) * d)
}

#' Reference distribution for the extrapolation flag
#'
#' Stores the training mean and covariance of the model features and the 95th
#' percentile of the training rows' own squared distances.
#'
#' @param design numeric data.frame of training features
#' @return list(columns, center, cov, threshold, quantile)
#' @export
sim_extrapolation_reference <- function(design, quantile = 0.95) {
  x <- as.matrix(design)
  center <- colMeans(x)
  cv <- if (nrow(x) > 1) stats::cov(x) else diag(0, ncol(x))
  d2 <- sim_mahalanobis(x, center, cv)
  list(columns = colnames(x), center = center, cov = cv,
       threshold = unname(stats::quantile(d2, quantile, names = FALSE)),
       quantile = quantile)
}

#' Is a scenario outside the training data?
#'
#' @param reference from [sim_extrapolation_reference()] (artifact$extrapolation)
#' @param design numeric data.frame of scenario features
#' @return data.frame(d2, threshold, extrapolating)
#' @export
sim_extrapolation_flag <- function(reference, design) {
  x <- as.matrix(as.data.frame(design)[, reference$columns, drop = FALSE])
  d2 <- sim_mahalanobis(x, reference$center, reference$cov)
  data.frame(d2 = d2, threshold = reference$threshold,
             extrapolating = is.na(d2) | d2 > reference$threshold)
}

# ---------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------

#' Fit one species' negative-binomial GLMM
#'
#' detections ~ offset(log(camera_days)) + features + (1 | study_id), family
#' nbinom2. Columns whose effect cannot be estimated are dropped before
#' fitting: those constant within the data, and those that are a linear
#' combination of the others (see [sim_independent_terms()]). The caller sees
#' what was used in `terms` and what was aliased in `aliased`; prediction
#' reports a scenario that sets a dropped term (see [sim_predict()]). When a
#' species shows no overdispersion the negative-binomial fit does not
#' converge, and the species is refitted as Poisson (`family`).
#'
#' @param design numeric data.frame of features
#' @param detections numeric counts
#' @param camera_days numeric effort
#' @param study_id study identifiers (random intercept)
#' @return list(status, message, family ("nbinom2", or "poisson" when the
#'   data show no overdispersion), beta, vcov, sd_study, theta, aic, n, terms,
#'   aliased, formula)
#' @export
sim_fit_species <- function(design, detections, camera_days, study_id) {
  if (!requireNamespace("glmmTMB", quietly = TRUE)) {
    stop("sim_fit_species needs the glmmTMB package")
  }
  varying <- vapply(design, function(v) length(unique(v[!is.na(v)])) > 1,
                    logical(1))
  terms <- sim_independent_terms(design, names(design)[varying])
  aliased <- setdiff(names(design)[varying], terms)
  dat <- design[, terms, drop = FALSE]
  dat$detections <- detections
  dat$camera_days <- camera_days
  dat$study_id <- factor(study_id)
  rhs <- c(if (length(terms)) terms else "1", "offset(log(camera_days))",
           if (nlevels(dat$study_id) > 1) "(1 | study_id)")
  form <- stats::as.formula(paste("detections ~", paste(rhs, collapse = " + ")))

  res <- .fit_glmm(form, dat, "nbinom2")
  # Without overdispersion the negative-binomial size parameter runs off to
  # infinity and the optimiser stops at its iteration limit (convergence 1),
  # although the coefficients are fine. Poisson is that limit, so refit as
  # Poisson rather than withhold a well-supported species.
  if (!identical(res$status, "ok") && isTRUE(res$theta > SIM_THETA_POISSON)) {
    pois <- .fit_glmm(form, dat, "poisson")
    if (identical(pois$status, "ok")) {
      pois$message <- paste0("negative binomial did not converge (",
                             res$message, "; size ", signif(res$theta, 3),
                             "): no overdispersion, fitted as Poisson")
      res <- pois
    }
  }
  res$aliased <- c(aliased, res$aliased)
  res$terms <- setdiff(terms, res$aliased)
  res$n <- nrow(dat)
  res$formula <- paste(deparse(form), collapse = " ")
  res
}

# Negative-binomial size above which the data are treated as Poisson.
SIM_THETA_POISSON <- 1e4

#' Fit one glmmTMB family and summarise it for the artifact
#' @return list(status, message, family, beta, vcov, sd_study, theta, aic,
#'   aliased)
#' @noRd
.fit_glmm <- function(form, dat, family) {
  fam <- switch(family, nbinom2 = glmmTMB::nbinom2(), poisson = stats::poisson())
  fit <- tryCatch(
    suppressWarnings(glmmTMB::glmmTMB(form, data = dat, family = fam)),
    error = function(e) e)
  if (inherits(fit, "error")) {
    return(list(status = "failed", message = conditionMessage(fit),
                family = family, aliased = character(0)))
  }
  beta <- glmmTMB::fixef(fit)$cond
  vc <- tryCatch(as.matrix(stats::vcov(fit)$cond), error = function(e) NULL)
  # glmmTMB drops near-aliased columns the QR screen let through, leaving NA
  # coefficients. Treat them as aliased too rather than failing the species.
  na_beta <- names(beta)[is.na(beta)]
  if (length(na_beta)) {
    beta <- beta[!is.na(beta)]
    if (!is.null(vc) && all(names(beta) %in% rownames(vc))) {
      vc <- vc[names(beta), names(beta), drop = FALSE]
    }
  }
  pd_hess <- isTRUE(fit$sdr$pdHess)
  converged <- identical(as.integer(fit$fit$convergence), 0L) && pd_hess &&
    !is.null(vc) && all(is.finite(beta)) && all(is.finite(vc))
  sd_study <- 0
  if (nlevels(dat$study_id) > 1) {
    vcor <- glmmTMB::VarCorr(fit)$cond$study_id
    sd_study <- as.numeric(attr(vcor, "stddev"))
    if (!length(sd_study) || !is.finite(sd_study)) sd_study <- NA_real_
  }
  list(
    status = if (converged) "ok" else "not_converged",
    message = if (converged) "" else
      paste0("convergence=", fit$fit$convergence, ", pdHess=", pd_hess),
    family = family,
    beta = beta, vcov = vc, sd_study = sd_study,
    theta = if (family == "nbinom2") as.numeric(glmmTMB::sigma(fit)) else Inf,
    aic = tryCatch(stats::AIC(fit), error = function(e) NA_real_),
    aliased = setdiff(na_beta, "(Intercept)"))
}

#' Feature columns that can be estimated together with an intercept
#'
#' Land-cover shares around a site often sum to (nearly) one, and facility
#' attributes are constant within a facility, so some training columns are
#' linear combinations of others. glmmTMB would drop them itself but leave NA
#' coefficients and an incomplete covariance, which would fail every species.
#' A pivoted QR of `cbind(1, terms)` (complete rows) keeps the first
#' independent set, in column order, so the choice is deterministic.
#'
#' @param design numeric data.frame of features
#' @param terms candidate column names (in priority order)
#' @param tol QR tolerance on the scaled columns
#' @return character subset of `terms`
#' @export
sim_independent_terms <- function(design, terms, tol = 1e-7) {
  if (length(terms) == 0) return(character(0))
  x <- as.matrix(as.data.frame(design)[, terms, drop = FALSE])
  x <- x[stats::complete.cases(x), , drop = FALSE]
  if (nrow(x) == 0) return(character(0))
  # Scale so the tolerance means the same for elevation (km) and shares.
  sds <- apply(x, 2, stats::sd)
  sds[!is.finite(sds) | sds == 0] <- 1
  x <- cbind(1, sweep(x, 2, colMeans(x)) / rep(sds, each = nrow(x)))
  q <- qr(x, tol = tol)
  keep <- sort(q$pivot[seq_len(q$rank)])
  terms[setdiff(keep, 1L) - 1L]
}

#' Build the complete model artifact from training data
#'
#' @param training data.frame from mart.sim_training_set (one row per
#'   deployment x species)
#' @param covariates data.frame, one row per training row's landscape key,
#'   already joined: must have `deployment_pk` and the site_covariates()
#'   columns (see apps/jobs/fit_sim_model.R)
#' @param min_studies,min_owners release thresholds
#' @param landscape_terms see [sim_landscape_terms()]
#' @param fit_fun fitting function (replaceable in tests)
#' @return list: the artifact (see the package README for its fields)
#' @export
sim_build_artifact <- function(training, covariates,
                               min_studies = sim_thresholds()[["min_studies"]],
                               min_owners = sim_thresholds()[["min_owners"]],
                               landscape_terms = sim_landscape_terms(),
                               fit_fun = sim_fit_species) {
  prep <- sim_prepare_training(training)
  covariates <- as.data.frame(covariates)
  covariates$deployment_pk <- .as_key(covariates$deployment_pk)
  deps <- merge(prep$deployments, covariates, by = "deployment_pk", all.x = TRUE)
  spec <- sim_design_spec(deps, landscape_terms)
  design <- sim_design_frame(deps, spec)
  complete <- stats::complete.cases(design)
  deps <- deps[complete, , drop = FALSE]
  design <- design[complete, , drop = FALSE]
  log_msg("Training design: ", nrow(design), " deployment(s) with complete ",
          "features (", sum(!complete), " dropped for missing covariates).")
  if (nrow(design) < 2) {
    # Not even an extrapolation reference can be built from this; the usual
    # cause is that covariates_refresh.R has not run for the training sites.
    stop("sim_build_artifact: fewer than 2 training deployments have complete ",
         "covariates (", sum(!complete), " lack them)")
  }

  support <- sim_species_support(prep$detections, deps)
  species <- merge(prep$species, support, by = "scientific_name", all.x = TRUE)
  for (k in c("n_studies", "n_owners", "n_deployments", "n_detections")) {
    species[[k]][is.na(species[[k]])] <- 0
  }
  species$meets_rule <- sim_release_rule(species$n_studies, species$n_owners,
                                         min_studies, min_owners)

  fits <- list()
  for (i in seq_len(nrow(species))) {
    sp <- species$scientific_name[i]
    if (!species$meets_rule[i]) {
      fits[[sp]] <- list(status = "below_threshold",
                         message = "fewer studies/owners than the release rule")
      next
    }
    d <- prep$detections[prep$detections$scientific_name == sp, ]
    d <- d[match(deps$deployment_pk, d$deployment_pk), ]
    log_msg("Fitting ", sp, " (", species$n_studies[i], " studies, ",
            species$n_owners[i], " owners) ...")
    fits[[sp]] <- fit_fun(design, d$detections, deps$camera_days, deps$study_id)
    log_msg("  ", sp, ": ", fits[[sp]]$status)
  }
  species$fit_status <- vapply(species$scientific_name,
                               function(sp) fits[[sp]]$status, character(1))
  species$released <- species$meets_rule & species$fit_status == "ok"

  list(
    artifact_version = SIM_ARTIFACT_VERSION,
    model = "solar_camtrap",
    fitted_at = format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC"),
    family = paste("nbinom2 (glmmTMB; Poisson for a species without",
                   "overdispersion), log link, offset log(camera_days),",
                   "(1 | study_id)"),
    thresholds = c(min_studies = min_studies, min_owners = min_owners),
    design = spec,
    extrapolation = sim_extrapolation_reference(design),
    species = species,
    fits = fits,
    training = list(
      n_deployments = nrow(deps),
      n_studies = length(unique(deps$study_id)),
      n_owners = length(unique(deps$owner_org_id)),
      n_facilities = length(unique(deps$facility_id[deps$facility == 1L])),
      n_control_deployments = sum(deps$facility == 0L),
      dropped_incomplete = sum(!complete),
      training_hash = sim_training_hash(training)),
    versions = c(R = paste(R.version$major, R.version$minor, sep = "."),
                 rewicov = as.character(utils::packageVersion("rewicov")),
                 glmmTMB = tryCatch(as.character(utils::packageVersion("glmmTMB")),
                                    error = function(e) NA_character_))
  )
}

#' Order-independent sha256 of the training rows
#' @noRd
sim_training_hash <- function(training) {
  t <- as.data.frame(training)
  t <- t[, sort(names(t)), drop = FALSE]
  lines <- do.call(paste, c(lapply(t, as.character), sep = "\t"))
  digest::digest(paste(sort(lines), collapse = "\n"), algo = "sha256",
                 serialize = FALSE)
}

# ---------------------------------------------------------------------------
# Prediction
# ---------------------------------------------------------------------------

#' Species the app may show
#'
#' A species must pass the release rule in the artifact AND, when the
#' warehouse answered, be `released = true` in sim.model_species for the run.
#'
#' @param artifact model artifact
#' @param db_released character species names released in the database, or
#'   NULL when the database was not consulted
#' @return character vector of species names
#' @export
sim_released_species <- function(artifact, db_released = NULL) {
  sp <- artifact$species
  ok <- sp$scientific_name[sp$released %in% TRUE &
    sim_release_rule(sp$n_studies, sp$n_owners,
                     artifact$thresholds[["min_studies"]],
                     artifact$thresholds[["min_owners"]])]
  if (!is.null(db_released)) ok <- intersect(ok, db_released)
  sort(ok)
}

#' Expected detections per 100 camera-days with an interval
#'
#' The point estimate is the expected count for a typical study
#' (random effect at zero). The interval adds the between-study variance to
#' the coefficient uncertainty, because a new site is effectively a new study:
#' exp(eta +/- z * sqrt(x'Vx + sd_study^2)).
#'
#' @param artifact model artifact
#' @param scenarios data.frame of scenarios (columns as for
#'   [sim_design_frame()]) with a `scenario` label column
#' @param species character species to predict (default: all fitted)
#' @param level interval level (default 0.8)
#' @return data.frame(scenario, scientific_name, rate_per_100, lower, upper,
#'   unsupported_terms)
#' @export
sim_predict <- function(artifact, scenarios, species = NULL, level = 0.8) {
  design <- sim_design_frame(scenarios, artifact$design)
  labels <- if ("scenario" %in% names(scenarios)) as.character(scenarios$scenario) else
    paste0("scenario_", seq_len(nrow(scenarios)))
  if (is.null(species)) {
    species <- names(Filter(function(f) identical(f$status, "ok"), artifact$fits))
  }
  z <- stats::qnorm(1 - (1 - level) / 2)
  rows <- list()
  for (sp in species) {
    f <- artifact$fits[[sp]]
    if (is.null(f) || !identical(f$status, "ok")) next
    cols <- setdiff(names(f$beta), "(Intercept)")
    x <- cbind(1, as.matrix(design[, cols, drop = FALSE]))
    colnames(x) <- c("(Intercept)", cols)
    x <- x[, names(f$beta), drop = FALSE]
    eta <- as.vector(x %*% f$beta) + log(100)
    se <- sqrt(rowSums((x %*% f$vcov) * x) + ifelse(is.na(f$sd_study), 0, f$sd_study^2))
    # Terms the model could not estimate (constant in training) but that the
    # scenario sets: the prediction silently ignores them, so say so. Aliased
    # terms are not reported: they are linear combinations of terms the model
    # did estimate (e.g. the last land-cover share), so their effect is in the
    # prediction already.
    dropped <- setdiff(names(design), c(cols, f$aliased))
    unsupported <- vapply(seq_len(nrow(design)), function(i) {
      used <- dropped[abs(as.numeric(design[i, dropped])) > 1e-9]
      paste(used, collapse = ", ")
    }, character(1))
    rows[[sp]] <- data.frame(
      scenario = labels, scientific_name = sp,
      rate_per_100 = exp(eta), lower = exp(eta - z * se), upper = exp(eta + z * se),
      unsupported_terms = unsupported, stringsAsFactors = FALSE)
  }
  if (length(rows) == 0) {
    return(data.frame(scenario = character(0), scientific_name = character(0),
                      rate_per_100 = numeric(0), lower = numeric(0),
                      upper = numeric(0), unsupported_terms = character(0)))
  }
  out <- dplyr::bind_rows(rows)
  rownames(out) <- NULL
  out
}

#' The user's scenario plus its comparisons
#'
#' "No facility" keeps the site and landscape and removes the facility; each
#' alternative changes one management choice of the user's design.
#'
#' @param base one-row data.frame: the user's scenario (facility = 1)
#' @return data.frame of scenarios with a `scenario` label column
#' @export
sim_comparison_scenarios <- function(base) {
  base <- as.data.frame(base)[1, , drop = FALSE]
  base$facility <- 1L
  mk <- function(label, ...) {
    s <- base
    changes <- list(...)
    for (nm in names(changes)) s[[nm]] <- changes[[nm]]
    s$scenario <- label
    s
  }
  current_veg <- if ("vegetation_mgmt" %in% names(base)) base$vegetation_mgmt else NA
  current_fence <- isTRUE(as.logical(base$wildlife_permeable_fence))
  out <- list(mk("Your design"), mk("No facility", facility = 0L))
  for (v in sim_vocabulary()$vegetation_mgmt) {
    if (!identical(v, current_veg)) {
      out[[length(out) + 1]] <- mk(paste0("Vegetation: ", v), vegetation_mgmt = v)
    }
  }
  out[[length(out) + 1]] <- mk(
    if (current_fence) "Fence: not wildlife-permeable" else "Fence: wildlife-permeable",
    wildlife_permeable_fence = !current_fence)
  res <- dplyr::bind_rows(out)
  rownames(res) <- NULL
  res
}
