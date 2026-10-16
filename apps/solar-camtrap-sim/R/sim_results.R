# Turning inputs into predictions, tables, the model card and caveats.
#
# Pure functions of (model, inputs, landscape) so they are tested without a
# running app; the server only wires them to reactives.

#' One-row scenario from the build/management inputs and the landscape
#'
#' @param y named list of the "Y" inputs (capacity_mw, footprint_ha,
#'   panel_mount, panel_height_min_m, row_spacing_m, fence_type,
#'   wildlife_permeable_fence, vegetation_cover, vegetation_mgmt, lighting)
#' @param landscape one-row data.frame of site_covariates() columns
#' @param drawn_area_ha footprint of a drawn polygon (overrides the input)
#' @return one-row data.frame with facility = 1
build_scenario <- function(y, landscape, drawn_area_ha = NA_real_) {
  area <- if (!is.na(drawn_area_ha)) drawn_area_ha else as.numeric(y$footprint_ha)
  base <- data.frame(
    facility = 1L,
    capacity_mw = as.numeric(y$capacity_mw),
    total_area_ha = area,
    panel_mount = as.character(y$panel_mount),
    panel_height_min_m = as.numeric(y$panel_height_min_m),
    row_spacing_m = as.numeric(y$row_spacing_m),
    fence_type = as.character(y$fence_type),
    wildlife_permeable_fence = isTRUE(y$wildlife_permeable_fence),
    vegetation_cover = as.character(y$vegetation_cover),
    vegetation_mgmt = as.character(y$vegetation_mgmt),
    lighting = as.character(y$lighting),
    stringsAsFactors = FALSE)
  land <- as.data.frame(landscape)
  land <- land[, setdiff(names(land), c("uid", "archetype", names(base))), drop = FALSE]
  cbind(base, land)
}

#' Run the model for a scenario and its comparisons
#'
#' @param model from current_model()
#' @param base one-row scenario from build_scenario()
#' @return list(predictions, extrapolation, missing_terms, design)
simulate <- function(model, base) {
  art <- model$artifact
  scenarios <- rewicov::sim_comparison_scenarios(base)
  pred <- rewicov::sim_predict(art, scenarios, species = model$released, level = 0.8)
  design <- rewicov::sim_design_frame(base, art$design)
  # A landscape term the site lacks (e.g. elevation unavailable) makes every
  # prediction NA; report it instead of showing empty numbers.
  missing <- names(design)[vapply(design, function(v) anyNA(v), logical(1))]
  extrap <- if (length(missing) == 0) {
    rewicov::sim_extrapolation_flag(art$extrapolation, design)
  } else {
    data.frame(d2 = NA_real_, threshold = art$extrapolation$threshold,
               extrapolating = TRUE)
  }
  list(predictions = pred, extrapolation = extrap, missing_terms = missing,
       design = design)
}

#' Species table: your design vs no facility
summary_table <- function(pred) {
  if (is.null(pred) || nrow(pred) == 0) return(NULL)
  fmt <- function(est, lo, hi) {
    ifelse(is.na(est), "not available",
           sprintf("%.1f (%.1f to %.1f)", est, lo, hi))
  }
  yours <- pred[pred$scenario == "Your design", ]
  none <- pred[pred$scenario == "No facility", ]
  none <- none[match(yours$scientific_name, none$scientific_name), ]
  ratio <- yours$rate_per_100 / none$rate_per_100
  data.frame(
    Species = yours$scientific_name,
    `Your design` = fmt(yours$rate_per_100, yours$lower, yours$upper),
    `No facility` = fmt(none$rate_per_100, none$lower, none$upper),
    `Change vs no facility` = ifelse(is.na(ratio), "",
                                     sprintf("%+.0f%%", (ratio - 1) * 100)),
    check.names = FALSE, stringsAsFactors = FALSE)
}

#' Species x alternative-management table (point estimates)
alternatives_table <- function(pred) {
  if (is.null(pred) || nrow(pred) == 0) return(NULL)
  wide <- tidyr::pivot_wider(
    pred[, c("scientific_name", "scenario", "rate_per_100")],
    names_from = "scenario", values_from = "rate_per_100")
  wide <- as.data.frame(wide, check.names = FALSE)
  names(wide)[1] <- "Species"
  num <- vapply(wide, is.numeric, logical(1))
  wide[num] <- lapply(wide[num], function(v) sprintf("%.1f", v))
  wide
}

#' CSV export: every scenario x species, with the inputs that produced it
download_frame <- function(model, base, result) {
  pred <- result$predictions
  if (is.null(pred) || nrow(pred) == 0) return(data.frame())
  meta <- base[rep(1, nrow(pred)),
               intersect(c("capacity_mw", "total_area_ha", "panel_mount",
                           "panel_height_min_m", "row_spacing_m", "fence_type",
                           "wildlife_permeable_fence", "vegetation_cover",
                           "vegetation_mgmt", "lighting"), names(base)),
               drop = FALSE]
  names(pred)[names(pred) == "rate_per_100"] <- "detections_per_100_camera_days"
  names(pred)[names(pred) == "lower"] <- "lower_80"
  names(pred)[names(pred) == "upper"] <- "upper_80"
  cbind(pred,
        model_run_id = model$run$run_id %||% NA,
        model_fitted_at = model$artifact$fitted_at,
        extrapolating = result$extrapolation$extrapolating[1],
        meta, row.names = NULL)
}

`%||%` <- function(a, b) if (is.null(a) || length(a) == 0) b else a

#' The caveats panel: standing limitations plus scenario-specific warnings
caveats_ui <- function(model = NULL, result = NULL, nlcd_year = 2021L) {
  specific <- list()
  if (!is.null(result)) {
    if (isTRUE(result$extrapolation$extrapolating[1])) {
      specific <- c(specific, list(shiny::tags$li(shiny::tags$strong(
        "Your inputs are outside the range of the training data"),
        " (Mahalanobis distance above the 95th percentile of the training ",
        "sites). Treat the numbers as a guess, not an estimate.")))
    }
    if (length(result$missing_terms)) {
      specific <- c(specific, list(shiny::tags$li(
        "Some landscape covariates could not be computed for this site: ",
        paste(result$missing_terms, collapse = ", "), ".")))
    }
    unsupported <- unique(unlist(strsplit(
      result$predictions$unsupported_terms[result$predictions$scenario == "Your design"],
      ", ", fixed = TRUE)))
    unsupported <- unsupported[nzchar(unsupported)]
    if (length(unsupported)) {
      specific <- c(specific, list(shiny::tags$li(
        "The training data have no facilities with ",
        paste(unsupported, collapse = ", "),
        ", so the model cannot tell you their effect; it is ignored.")))
    }
  }
  shiny::tagList(
    if (length(specific)) shiny::tags$div(
      class = "alert alert-warning", role = "alert",
      shiny::tags$ul(specific)),
    shiny::tags$ul(
      shiny::tags$li("Predictions are detections per 100 camera-days for a ",
                     "typical study. The 80% interval includes the variation ",
                     "between studies, because a new facility is a new study."),
      shiny::tags$li("The model is trained only on public data and data whose ",
                     "owners opted in to aggregate use. A species is shown only ",
                     "when at least ", model$artifact$thresholds[["min_studies"]] %||% 5,
                     " studies from ", model$artifact$thresholds[["min_owners"]] %||% 3,
                     " owners detected it."),
      shiny::tags$li("Detections are not abundance: camera placement, ",
                     "detectability and season all affect them."),
      shiny::tags$li("Landscape covariates use NLCD ", nlcd_year, " land cover. ",
                     "Where an existing facility is already mapped in NLCD, the ",
                     "training landscape includes it; your site's does not."),
      shiny::tags$li("Building and management inputs other than vegetation ",
                     "management, wildlife-permeable fencing, panel height and ",
                     "footprint are recorded with your scenario but are not ",
                     "used by this model version.")))
}

#' The model card
model_card_ui <- function(model) {
  if (is.null(model) || !is.null(model$error)) {
    return(shiny::tags$p(model$error %||% "No model is loaded."))
  }
  art <- model$artifact
  tr <- art$training
  sp <- art$species[art$species$scientific_name %in% model$released,
                    c("scientific_name", "n_studies", "n_owners", "n_deployments"),
                    drop = FALSE]
  names(sp) <- c("Species", "Studies", "Owners", "Deployments with detections")
  terms <- names(Filter(function(f) identical(f$status, "ok"), art$fits))
  any_fit <- if (length(terms)) art$fits[[terms[1]]] else NULL
  shiny::tagList(
    shiny::tags$h2("Model card"),
    shiny::tags$dl(
      shiny::tags$dt("Model"), shiny::tags$dd(art$model %||% "solar_camtrap"),
      shiny::tags$dt("Fitted"), shiny::tags$dd(art$fitted_at),
      shiny::tags$dt("Run"), shiny::tags$dd(model$run$run_id %||% "local file"),
      shiny::tags$dt("Family"), shiny::tags$dd(art$family),
      shiny::tags$dt("Formula (per species)"),
      shiny::tags$dd(shiny::tags$code(any_fit$formula %||% "not available")),
      shiny::tags$dt("Training data"),
      shiny::tags$dd(sprintf(
        "%s deployments (%s at %s solar facilities, %s controls) from %s studies and %s owners",
        tr$n_deployments, tr$n_deployments - tr$n_control_deployments,
        tr$n_facilities, tr$n_control_deployments, tr$n_studies, tr$n_owners)),
      shiny::tags$dt("Release rule"),
      shiny::tags$dd(sprintf("at least %s studies from %s owners detected the species",
                             art$thresholds[["min_studies"]],
                             art$thresholds[["min_owners"]])),
      shiny::tags$dt("Landscape terms"),
      shiny::tags$dd(paste(vapply(art$design$landscape_terms, `[[`, "", "name"),
                           collapse = ", ")),
      shiny::tags$dt("Training hash"), shiny::tags$dd(shiny::tags$code(tr$training_hash)),
      shiny::tags$dt("Software"),
      shiny::tags$dd(paste(names(art$versions), art$versions, collapse = "; "))),
    shiny::tags$h3("Intended use"),
    shiny::tags$p("Screening-level comparison of siting and management options ",
                  "for solar facilities. Not a substitute for site surveys or ",
                  "for regulatory assessment."),
    shiny::tags$h3("Released species"),
    if (nrow(sp)) html_table(sp) else
      shiny::tags$p("No species meets the release rule yet."))
}

#' A plain Bootstrap table from a data.frame (values are HTML-escaped)
html_table <- function(df) {
  shiny::tags$table(
    class = "table table-sm",
    shiny::tags$thead(shiny::tags$tr(lapply(names(df), shiny::tags$th))),
    shiny::tags$tbody(lapply(seq_len(nrow(df)), function(i) {
      shiny::tags$tr(lapply(df[i, , drop = TRUE], function(v) shiny::tags$td(as.character(v))))
    })))
}
