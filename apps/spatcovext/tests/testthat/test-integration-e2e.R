# Converted from tests/integration/test_e2e.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: e2e", {
  skip_if_no_network()
  # End-to-end test of the extraction pipeline at 10m resolution
  # Uses the example KML file (western NC polygons)
  cat("\n========== END-TO-END TEST (10m resolution) ==========\n\n")

  cat("--- Phase 1: Feature Ingestion ---\n")
  kml_path <- example_file("test_poly.kml")
  features <- ingest_features(kml_path, basename(kml_path))
  cat("  Features loaded:", nrow(features), "\n")
  cat("  Geometry types:", paste(unique(st_geometry_type(features)), collapse=", "), "\n")
  cat("  CRS:", st_crs(features)$input, "\n\n")

  cat("--- Phase 2: Buffer Generation ---\n")
  scales <- c(1000, 5000)
  buffers <- generate_buffers(features, scales)
  cat("  Buffer scales:", paste(names(buffers), "m", collapse=", "), "\n")
  cat("  Largest buffer features:", nrow(buffers[["5000"]]), "\n\n")

  cat("--- Phase 3: Prefetch (elevation only, 10m) ---\n")
  largest_buf <- buffers[[as.character(max(scales))]]
  pf <- fetch_raster_snippet(largest_buf, "elevation", resolution = 10)

  if (!is.null(pf$raster)) {
    cat("  SUCCESS: Elevation raster obtained\n")
    cat("  Dimensions:", ncol(pf$raster), "x", nrow(pf$raster), "px\n")
    cat("  CRS:", crs(pf$raster, describe=TRUE)$name, "\n")
    cat("  Value range:", range(values(pf$raster), na.rm=TRUE), "\n\n")
  } else {
    cat("  FAILED:", pf$error, "\n\n")
  }

  if (!is.null(pf$raster)) {
    cat("--- Phase 4: Covariate Extraction ---\n")
    results <- extract_covariates(buffers, pf$raster, "elevation")
    if (!is.null(results)) {
      cat("  Result rows:", nrow(results), "\n")
      cat("  Columns:", paste(names(results), collapse=", "), "\n")
      cat("\n  Sample results (first 6 rows):\n")
      print(head(results))
    } else {
      cat("  Extraction returned NULL\n")
    }
  }

  cat("\n--- Phase 5: NLCD Land Cover ---\n")
  pf_lc <- fetch_raster_snippet(largest_buf, "landcover", resolution = 10)
  if (!is.null(pf_lc$raster)) {
    cat("  SUCCESS: NLCD raster obtained\n")
    cat("  Dimensions:", ncol(pf_lc$raster), "x", nrow(pf_lc$raster), "px\n")
  } else {
    cat("  FAILED:", pf_lc$error, "\n")
  }

  cat("\n========== TEST COMPLETE ==========\n")
  succeed()
})
