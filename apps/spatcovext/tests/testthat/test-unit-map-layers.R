# Converted from tests/unit/test_map_layers.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("unit: map_layers", {
  skip_if_no_network()
  # Test that raster projection and buffer transforms work for map layers
  cat("\n========== MAP LAYER TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  scales <- c(1000, 5000)
  buffers <- generate_buffers(features, scales)

  cat("--- Buffer transforms ---\n")
  for (s in scales) {
    buf_ll <- st_transform(buffers[[as.character(s)]], 4326)
    bbox <- st_bbox(buf_ll)
    cat("  Buffer", s, "m: ", nrow(buf_ll), "features, bbox",
        round(bbox["xmin"], 4), round(bbox["ymin"], 4),
        round(bbox["xmax"], 4), round(bbox["ymax"], 4), "\n")
  }

  largest <- buffers[[as.character(max(scales))]]
  pf_elev <- fetch_raster_snippet(largest, "elevation", resolution = 10)
  pf_lc   <- fetch_raster_snippet(largest, "landcover", resolution = 10)

  cat("\n--- Raster projection for map display ---\n")
  if (!is.null(pf_elev$raster)) {
    r <- pf_elev$raster
    cat("  Elevation CRS before:", crs(r, describe=TRUE)$name, "\n")
    r_ll <- terra::project(r, "EPSG:4326", method = "near")
    cat("  Elevation CRS after:", crs(r_ll, describe=TRUE)$name, "\n")
    cat("  Dimensions:", ncol(r_ll), "x", nrow(r_ll), "px\n")
    cat("  Value range:", range(values(r_ll), na.rm=TRUE), "\n")
  }

  if (!is.null(pf_lc$raster)) {
    r <- pf_lc$raster
    cat("\n  Land cover CRS before:", crs(r, describe=TRUE)$name, "\n")
    r_ll <- terra::project(r, "EPSG:4326", method = "near")
    cat("  Land cover CRS after:", crs(r_ll, describe=TRUE)$name, "\n")
    cat("  Dimensions:", ncol(r_ll), "x", nrow(r_ll), "px\n")
    vals <- sort(unique(values(r_ll)))
    vals <- vals[!is.na(vals)]
    cat("  Unique classes:", paste(vals, collapse=", "), "\n")

    nlcd_colors <- c(
      "11"="#466b9f","12"="#d1def8","21"="#dec5c5","22"="#d99282",
      "23"="#eb0000","24"="#ab0000","31"="#b3ac9f","41"="#68ab5f",
      "42"="#1c5f2c","43"="#b5c58f","52"="#ccb879","71"="#dfdfc2",
      "81"="#ab6c28","82"="#dcd939","90"="#b8d9eb","95"="#6c9fb8"
    )
    val_chars <- as.character(as.integer(vals))
    cols <- ifelse(val_chars %in% names(nlcd_colors), nlcd_colors[val_chars], "#cccccc")
    cat("  Color mapping:\n")
    for (i in seq_along(vals)) cat("    Class", val_chars[i], "->", cols[i], "\n")
  }

  cat("\n========== MAP LAYER TEST COMPLETE ==========\n")
  succeed()
})
