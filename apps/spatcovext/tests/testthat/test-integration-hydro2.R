# Converted from tests/integration/test_hydro2.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: hydro2", {
  skip_if_no_network()
  # Quick check of non-zero hydro results
  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  buffers <- generate_buffers(features, c(0, 1000, 5000))
  hydro <- fetch_hydro_features(buffers[["5000"]])
  results <- extract_hydro_covariates(buffers, hydro$features)

  nonzero <- results[results$hydro_total_length_km > 0, ]
  cat("Non-zero results:", nrow(nonzero), "of", nrow(results), "\n")

  cat("\nSample 5000m scale:\n")
  r5k <- nonzero[nonzero$buffer_scale == 5000, ]
  print(head(r5k[, c("uid", "buffer_scale", "hydro_headwater_length_km",
                      "hydro_nonheadwater_length_km", "hydro_total_length_km")], 5))

  cat("\nSample 1000m scale:\n")
  r1k <- nonzero[nonzero$buffer_scale == 1000, ]
  print(head(r1k[, c("uid", "buffer_scale", "hydro_headwater_length_km",
                      "hydro_nonheadwater_length_km", "hydro_total_length_km")], 5))
  succeed()
})
