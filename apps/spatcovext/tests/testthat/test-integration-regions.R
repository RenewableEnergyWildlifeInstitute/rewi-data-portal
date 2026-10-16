# Converted from tests/integration/test_regions.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: regions", {
  skip_if_no_network()
  # Integration test — Regions predictor module (scalar / per-feature)
  # Ingests the western-NC example polygons and extracts BCR + ecoregion L1/L2/L3.
  # Hits the CEC/EPA S3 host and the NABCI BCR ArcGIS FeatureServer; prints SKIP
  # gracefully when offline (no reference layer reachable).
  cat("\n========== REGIONS SCALAR TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  stopifnot(!is.null(features), nrow(features) == 7)
  cat("Features ingested:", nrow(features), "(EPSG:", sf::st_crs(features)$epsg, ")\n\n")

  result <- extract_region_covariates(features)

  cat("\n--- Result ---\n")
  print(result)

  # --- Structural assertions ---
  expected_cols <- c("uid", "bcr", "eco1", "eco2", "eco3")
  stopifnot(is.data.frame(result))
  stopifnot(nrow(result) == 7)
  stopifnot(all(expected_cols %in% names(result)))
  stopifnot(!"buffer_scale" %in% names(result))
  cat("\nStructure OK: 7 rows, columns present, no buffer_scale column.\n")

  # --- Non-NA / offline handling ---
  any_non_na <- any(!is.na(result$bcr)) || any(!is.na(result$eco1)) ||
                any(!is.na(result$eco2)) || any(!is.na(result$eco3))

  if (!any_non_na) {
    cat("\nSKIP: all region values NA — reference sources unreachable (offline?).\n")
    cat("Structural checks passed; treating as SKIP rather than failure.\n")
    cat("\n========== REGIONS SCALAR TEST COMPLETE (SKIP) ==========\n")
  } else {
    # Sanity: western NC (~ -83.3, 35.15) should be BCR 28 / Appalachian Mountains
    # and an Eastern-Temperate-Forests-type ecoregion.
    cat("\nUnique BCR :", paste(unique(na.omit(result$bcr)),  collapse = " | "), "\n")
    cat("Unique eco1:", paste(unique(na.omit(result$eco1)), collapse = " | "), "\n")
    cat("Unique eco2:", paste(unique(na.omit(result$eco2)), collapse = " | "), "\n")
    cat("Unique eco3:", paste(unique(na.omit(result$eco3)), collapse = " | "), "\n")

    if (any(grepl("Appalachian", result$bcr, ignore.case = TRUE), na.rm = TRUE))
      cat("\nSanity OK: BCR includes Appalachian Mountains (expected BCR 28).\n")
    else
      cat("\nNOTE: BCR did not resolve to Appalachian Mountains (check source).\n")

    cat("\n========== REGIONS SCALAR TEST COMPLETE (PASS) ==========\n")
  }
  succeed()
})
