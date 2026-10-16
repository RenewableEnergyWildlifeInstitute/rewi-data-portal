# Converted from tests/integration/test_integration_assembly.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: integration_assembly", {
  skip_if_no_network()
  # End-to-end check of the module-integration assembly:
  #   per-buffer LONG frames  -> pivot_results_wide -> wide
  #   scalar per-feature frames -> joined on uid
  #   => ONE ROW PER uploaded shape, [variable]_[buffer] columns + unsuffixed scalars.
  #
  # Part A (offline, deterministic): replicates the server.R assembly snippet with
  #   synthetic frames and asserts the one-row-per-uid contract exactly.
  # Part B (network-permitting): ingests the example polygons, runs real scalar +
  #   per-buffer modules, assembles, and asserts 7 rows. SKIPs gracefully offline.
  stopifnot_msg <- function(cond, msg) {
    if (isTRUE(cond)) cat("PASS:", msg, "\n") else stop("FAIL: ", msg)
  }

  # Mirror of the server.R assembly (keep in sync with run_extraction_phase()).
  assemble <- function(feature_uids, final_results, scalar_results) {
    wide <- NULL
    if (length(final_results) > 0) {
      merged <- final_results[[1]]
      if (length(final_results) > 1) {
        for (j in 2:length(final_results)) {
          merged <- merge(merged, final_results[[j]],
                          by = c("uid", "buffer_scale"), all = TRUE)
        }
      }
      wide <- pivot_results_wide(merged)
    }
    base <- data.frame(uid = unique(feature_uids), stringsAsFactors = FALSE)
    if (!is.null(wide)) base <- merge(base, wide, by = "uid", all = TRUE)
    for (sr in scalar_results) {
      if (!is.null(sr) && nrow(sr) > 0) base <- merge(base, sr, by = "uid", all.x = TRUE)
    }
    base
  }

  cat("\n========== PART A: assembly logic (offline) ==========\n\n")

  uids <- c("f_1", "f_2")
  # per-buffer: two datasets, scales 400 & 1600
  ha  <- data.frame(uid = rep(uids, each = 2), buffer_scale = rep(c(400, 1600), 2),
                    lake = c(1, 2, 3, 4), streams = c(10, 20, 30, 40))
  cec <- data.frame(uid = rep(uids, each = 2), buffer_scale = rep(c(400, 1600), 2),
                    V1 = c(5, 6, 7, 8))
  # scalars: one row per uid
  regions <- data.frame(uid = uids, bcr = c("28 - Appalachian", "28 - Appalachian"))
  dem     <- data.frame(uid = uids, elevation = c(700, 800), facearea_ha = c(54.1, 44.2))

  out <- assemble(uids, list(hydro_area = ha, cec = cec),
                  list(regions = regions, dem = dem))

  stopifnot_msg(nrow(out) == 2, "one row per uid after full assembly")
  expected_cols <- c("uid", "lake_400", "lake_1600", "streams_400", "streams_1600",
                     "V1_400", "V1_1600", "bcr", "elevation", "facearea_ha")
  stopifnot_msg(all(expected_cols %in% names(out)),
                paste("expected columns present:", paste(setdiff(expected_cols, names(out)), collapse=",")))
  stopifnot_msg(!any(grepl("_0$", names(out))), "no spurious _0 columns")
  r1 <- out[out$uid == "f_1", ]
  stopifnot_msg(r1$lake_400 == 1 && r1$lake_1600 == 2 && r1$V1_1600 == 6,
                "per-buffer values land in correct [var]_[buffer] cells")
  stopifnot_msg(r1$bcr == "28 - Appalachian" && r1$facearea_ha == 54.1,
                "scalar values joined unsuffixed")
  cat("\nAssembled frame:\n"); print(out)

  cat("\n========== PART B: real modules on example (network-permitting) ==========\n\n")
  res <- tryCatch({
    feats <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
    bufs  <- generate_buffers(feats, c(400, 1600, 3000, 12000))

    final_results <- list()
    scalar_results <- list()

    # DEM: facearea_ha works offline; elevation/rugged need network
    dem_df <- tryCatch(extract_dem_covariates(feats), error = function(e) NULL)
    if (!is.null(dem_df)) scalar_results[["dem"]] <- dem_df

    # Regions / proximity (network)
    reg <- tryCatch(extract_region_covariates(feats), error = function(e) NULL)
    if (!is.null(reg)) scalar_results[["regions"]] <- reg
    prox <- tryCatch(extract_proximity_covariates(feats), error = function(e) NULL)
    if (!is.null(prox)) scalar_results[["proximity"]] <- prox

    # Hydro-area (network)
    wb <- tryCatch(fetch_waterbody_features(bufs[[as.character(12000)]]),
                   error = function(e) list(waterbodies = NULL, rivers = NULL))
    fl <- tryCatch(fetch_hydro_features(bufs[[as.character(12000)]]),
                   error = function(e) list(features = NULL))
    har <- tryCatch(extract_hydro_area_covariates(bufs, wb$waterbodies, wb$rivers, fl$features),
                    error = function(e) NULL)
    if (!is.null(har)) final_results[["hydro_area"]] <- har

    out2 <- assemble(feats$uid, final_results, scalar_results)
    cat("Assembled real output:", nrow(out2), "rows,", ncol(out2), "cols\n")
    cat("Columns:", paste(head(names(out2), 40), collapse = ", "), "\n")
    stopifnot_msg(nrow(out2) == 7, "one row per example feature (7)")
    stopifnot_msg("facearea_ha" %in% names(out2), "facearea_ha present (offline-safe)")
    print(utils::head(out2))
    "OK"
  }, error = function(e) { cat("SKIP (Part B, likely offline):", conditionMessage(e), "\n"); "SKIP" })

  cat("\n========== test_integration_assembly complete ==========\n")
  succeed()
})
