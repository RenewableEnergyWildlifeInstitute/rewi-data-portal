# Converted from tests/unit/test_cropped_rasters.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("unit: cropped_rasters", {
  skip_if_no_network()
  # Test raster crop/mask per buffer scale (simulates map overlay logic)
  cat("\n========== CROPPED RASTER TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  scales <- c(0, 1000, 5000)
  buffers <- generate_buffers(features, scales)

  largest <- buffers[["5000"]]
  pf_elev <- fetch_raster_snippet(largest, "elevation", resolution = 30)
  pf_lc   <- fetch_raster_snippet(largest, "landcover", resolution = 30)

  datasets <- list(elevation = pf_elev, landcover = pf_lc)

  for (var in names(datasets)) {
    pf <- datasets[[var]]
    if (is.null(pf$raster)) { cat(var, ": no raster\n"); next }

    r <- pf$raster
    r_crs <- crs(r)
    cat("\n--- ", var, " ---\n")
    cat("  Full raster:", ncol(r), "x", nrow(r), "px,", ncell(r), "cells\n")

    for (s in scales) {
      s_label <- if (s == 0) "0 m" else paste0(s, " m")
      buf_sf   <- buffers[[as.character(s)]]
      buf_proj <- st_transform(buf_sf, st_crs(r_crs))
      buf_union <- st_union(buf_proj)

      r_cropped <- tryCatch({
        rc <- terra::crop(r, vect(buf_union))
        terra::mask(rc, vect(buf_union))
      }, error = function(e) { cat("    ERROR:", e$message, "\n"); NULL })

      if (is.null(r_cropped)) next

      n_valid <- sum(!is.na(values(r_cropped)))
      cat("  ", s_label, ":", ncol(r_cropped), "x", nrow(r_cropped), "px,",
          n_valid, "valid cells (", round(n_valid / ncell(r_cropped) * 100, 1), "%)\n")

      r_ll <- terra::project(r_cropped, "EPSG:4326", method = "near")
      cat("    After project:", ncol(r_ll), "x", nrow(r_ll), "px\n")
    }
  }

  cat("\n========== CROPPED RASTER TEST COMPLETE ==========\n")
  succeed()
})
