# Test that buffer rings (donuts) are generated correctly
local({ f <- tryCatch(normalizePath(sys.frame(1)$ofile), error = function(e) NULL); if (!is.null(f)) setwd(normalizePath(file.path(dirname(f), "../.."))) })
source("src/extraction-logic.R")

cat("\n========== BUFFER RING TEST ==========\n\n")

features <- ingest_features("data/example/test_poly.kml", "test_poly.kml")
cat("Features:", nrow(features), "\n\n")

scales <- c(0, 1000, 5000)
buffers <- generate_buffers(features, scales)

for (s in scales) {
  buf <- buffers[[as.character(s)]]
  cat("Scale", s, "m:\n")
  cat("  Rows:", nrow(buf), "\n")
  cat("  Geometry types:", paste(unique(st_geometry_type(buf)), collapse=", "), "\n")

  areas <- as.numeric(st_area(buf))
  cat("  Area range:", round(min(areas)), "-", round(max(areas)), "sq m\n")

  if (s == 0) {
    cat("  (0m scale — polygon features with no outward buffer)\n")
  } else {
    # Centroids of original polygons should NOT be inside the donut ring
    feat_proj <- st_transform(features, st_crs(buf))
    centroids <- st_centroid(feat_proj)
    inside <- st_intersects(centroids, buf, sparse = FALSE)
    n_inside <- sum(diag(inside))
    cat("  Feature centroids inside ring:", n_inside, "/", nrow(features), "\n")
    if (n_inside == 0) {
      cat("  CORRECT: ring excludes the original polygon interior\n")
    } else {
      cat("  WARNING: some centroids still inside ring\n")
    }
  }
  cat("\n")
}

cat("--- Extraction test with rings ---\n")
largest <- buffers[["5000"]]
pf <- fetch_raster_snippet(
  st_buffer(st_transform(features, 5070), 5000) %>% st_transform(4326),
  "elevation", resolution = 30)

if (!is.null(pf$raster)) {
  results <- extract_covariates(buffers, pf$raster, "elevation")
  cat("Result rows:", nrow(results), "\n")
  cat("Scales in results:", paste(unique(results$buffer_scale), collapse=", "), "\n\n")

  cat("Sample values by scale:\n")
  for (s in scales) {
    vals <- results[results$buffer_scale == s, "elevation_mean"]
    cat("  ", s, "m: mean of means =", round(mean(vals, na.rm=TRUE), 2), "\n")
  }
}

cat("\n========== BUFFER RING TEST COMPLETE ==========\n")
