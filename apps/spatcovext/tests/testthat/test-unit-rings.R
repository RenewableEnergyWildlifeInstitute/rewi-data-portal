# Converted from tests/unit/test_rings.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("unit: rings", {
  # Test that cumulative buffer DISKS are generated correctly.
  # Buffers are now full disks (everything within X m of the feature, INCLUDING
  # the feature interior), not annular rings — so larger scales must CONTAIN
  # smaller scales and the original footprint, with area increasing monotonically.
  cat("\n========== BUFFER DISK TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("Features:", nrow(features), "\n\n")

  scales  <- c(0, 400, 1600, 3000)
  buffers <- generate_buffers(features, scales)

  stopifnot(all(as.character(scales) %in% names(buffers)))

  # Footprint (scale 0) reprojected to the buffering CRS for containment checks
  feat_proj  <- st_transform(features, st_crs(buffers[["0"]]))
  n_feat     <- nrow(features)

  # Collect per-scale total area to assert monotonic growth.
  scale_areas <- numeric(length(scales))
  names(scale_areas) <- as.character(scales)

  for (s in scales) {
    buf <- buffers[[as.character(s)]]
    cat("Scale", s, "m:\n")
    cat("  Rows:", nrow(buf), "\n")
    cat("  Geometry types:", paste(unique(st_geometry_type(buf)), collapse = ", "), "\n")

    stopifnot(nrow(buf) == n_feat)
    stopifnot(all(buf$buffer_scale == s))

    areas <- as.numeric(st_area(buf))
    scale_areas[as.character(s)] <- sum(areas)
    cat("  Area range:", round(min(areas)), "-", round(max(areas)), "sq m\n")
    cat("\n")
  }

  # --- Assertion 1: total area increases monotonically with scale ---
  cat("Total area by scale (sq m):\n")
  for (s in scales) cat("  ", s, "m:", round(scale_areas[as.character(s)]), "\n")
  stopifnot(all(diff(scale_areas) > 0))
  cat("CORRECT: area increases monotonically with scale\n\n")

  # --- Assertion 2: each disk contains the footprint, and larger contains smaller ---
  buf400  <- st_make_valid(buffers[["400"]])
  buf1600 <- st_make_valid(buffers[["1600"]])

  # 1600 m disk must cover the 400 m disk (per feature)
  covers_400 <- sum(diag(st_covers(buf1600, buf400, sparse = FALSE)))
  cat("1600 m disk covers 400 m disk:", covers_400, "/", n_feat, "\n")
  stopifnot(covers_400 == n_feat)

  # Both disks must cover the original footprint (per feature)
  covers_fp_400  <- sum(diag(st_covers(buf400,  feat_proj, sparse = FALSE)))
  covers_fp_1600 <- sum(diag(st_covers(buf1600, feat_proj, sparse = FALSE)))
  cat("400 m disk covers footprint: ", covers_fp_400,  "/", n_feat, "\n")
  cat("1600 m disk covers footprint:", covers_fp_1600, "/", n_feat, "\n")
  stopifnot(covers_fp_400 == n_feat)
  stopifnot(covers_fp_1600 == n_feat)
  cat("CORRECT: disks are cumulative and include the feature interior\n")

  cat("\n========== BUFFER DISK TEST COMPLETE ==========\n")
  succeed()
})
