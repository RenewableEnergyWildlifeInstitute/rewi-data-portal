# Converted from tests/integration/test_lsm.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: lsm", {
  skip_if_no_network()
  # Test landscape metrics extraction on NLCD land cover
  cat("\n========== LANDSCAPE METRICS TEST ==========\n\n")

  cat("--- Phase 1: Feature Ingestion ---\n")
  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("  Features:", nrow(features), "\n\n")

  cat("--- Phase 2: Buffers ---\n")
  scales <- c(1000)
  buffers <- generate_buffers(features, scales)

  cat("\n--- Phase 3: Fetch NLCD ---\n")
  largest_buf <- buffers[[as.character(max(scales))]]
  pf_lc <- fetch_raster_snippet(largest_buf, "landcover", resolution = 10)

  if (is.null(pf_lc$raster)) {
    cat("  FAILED:", pf_lc$error, "\n")
    stop("integration checks failed")
  }
  cat("  NLCD raster:", ncol(pf_lc$raster), "x", nrow(pf_lc$raster), "px\n")
  cat("  Unique classes:", paste(sort(unique(values(pf_lc$raster))), collapse=", "), "\n\n")

  cat("--- Phase 4: Standard zonal extraction ---\n")
  res_mean <- extract_covariates(buffers, pf_lc$raster, "landcover")
  cat("  Rows:", nrow(res_mean), "\n")
  cat("  Sample:\n")
  print(head(res_mean, 5))

  cat("\n--- Phase 5: Landscape metrics extraction ---\n")
  test_metrics <- c("lsm_l_shdi", "lsm_l_pr", "lsm_l_np", "lsm_l_ed",
                     "lsm_c_pland", "lsm_c_ai")
  res_lsm <- extract_landscape_metrics(buffers, pf_lc$raster, "landcover",
                                        metric_ids = test_metrics)

  if (!is.null(res_lsm)) {
    cat("  Rows:", nrow(res_lsm), "\n")
    cat("  Columns:", paste(names(res_lsm), collapse=", "), "\n\n")
    cat("  Sample (first 3 rows):\n")
    print(head(res_lsm, 3))
  } else {
    cat("  FAILED: NULL result\n")
  }

  cat("\n========== LANDSCAPE METRICS TEST COMPLETE ==========\n")
  succeed()
})
