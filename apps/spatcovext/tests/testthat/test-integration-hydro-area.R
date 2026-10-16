# Converted from tests/integration/test_hydro_area.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: hydro_area", {
  skip_if_no_network()
  # Integration test — Hydro-Area predictor module (NHDPlus HR polygons)
  #
  # Fetches NHDWaterbody / NHDArea polygons and NHDPlus HR flowlines for the
  # example AOI, then exercises extract_hydro_area_covariates() and
  # extract_river12(). Prints SKIP (no error) if the endpoints are offline.
  `%||%` <- function(a, b) if (is.null(a)) b else a

  cat("\n========== HYDRO-AREA TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("Features:", nrow(features), "\n")

  scales  <- c(400, 1600, 3000, 12000)
  buffers <- generate_buffers(features, scales)
  aoi     <- buffers[[as.character(max(scales))]]  # largest buffer

  cat("\n--- Fetching NHDPlus HR waterbody/river polygons ---\n")
  wb_res <- tryCatch(fetch_waterbody_features(aoi),
                     error = function(e) list(waterbodies = NULL, rivers = NULL,
                                              error = conditionMessage(e)))

  cat("\n--- Fetching NHDPlus HR flowlines ---\n")
  fl_res <- tryCatch(fetch_hydro_features(aoi),
                     error = function(e) list(features = NULL,
                                              error = conditionMessage(e)))

  offline <- is.null(wb_res$waterbodies) && is.null(wb_res$rivers) &&
             is.null(fl_res$features)
  if (offline) {
    cat("\nSKIP: no hydro polygon or flowline data returned (offline or empty AOI).\n")
    cat("  waterbody error:", wb_res$error %||% "none", "\n")
    cat("  flowline error :", fl_res$error  %||% "none", "\n")
  } else {
    wb <- wb_res$waterbodies
    rv <- wb_res$rivers
    fl <- fl_res$features
    cat("Waterbody polygons:", if (is.null(wb)) 0 else nrow(wb), "\n")
    cat("River polygons:    ", if (is.null(rv)) 0 else nrow(rv), "\n")
    cat("Flowlines:         ", if (is.null(fl)) 0 else nrow(fl), "\n")

    cat("\n--- extract_hydro_area_covariates() ---\n")
    long_df <- extract_hydro_area_covariates(buffers, wb, rv, fl)
    cat("Long df rows:", nrow(long_df), "\n")
    print(utils::head(long_df, 12))

    cat("\n--- extract_river12() ---\n")
    river_df <- extract_river12(features, rv)
    print(river_df)

    # ---- assertions ----
    expected_long <- c("uid", "buffer_scale", "lake", "pond", "wetland",
                       "streams", "stillw", "water")
    stopifnot(all(expected_long %in% names(long_df)))
    stopifnot(all(c("uid", "River") %in% names(river_df)))

    # Every uid present at every scale
    n_uid <- length(unique(features$uid))
    stopifnot(nrow(long_df) == n_uid * length(scales))
    stopifnot(setequal(unique(long_df$buffer_scale), scales))
    stopifnot(nrow(river_df) == n_uid)

    # Composite identities (within floating tolerance)
    tol <- 1e-6
    stopifnot(all(abs(long_df$stillw -
                      (long_df$wetland + long_df$pond + long_df$lake)) < tol))
    stopifnot(all(long_df$water >= long_df$stillw - tol))
    stopifnot(all(!is.na(long_df[, expected_long[-1]])))
    stopifnot(all(!is.na(river_df$River)))

    cat("\nPASS: hydro-area long df and River scalar validated.\n")
  }
  succeed()
})
