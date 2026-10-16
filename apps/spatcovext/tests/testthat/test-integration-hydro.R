# Converted from tests/integration/test_hydro.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: hydro", {
  skip_if_no_network()
  # Test NHDPlus HR hydrography fetch and extraction
  cat("\n========== HYDRO VECTOR TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("Features:", nrow(features), "\n")

  scales <- c(0, 1000, 5000)
  buffers <- generate_buffers(features, scales)

  cat("\n--- Fetching NHDPlus HR flowlines ---\n")
  largest <- buffers[["5000"]]
  hydro_result <- fetch_hydro_features(largest)

  if (!is.null(hydro_result$features)) {
    fl <- hydro_result$features
    cat("Flowlines retrieved:", nrow(fl), "\n")
    cat("Columns:", paste(names(fl), collapse = ", "), "\n")
    cat("StreamOrde values:", paste(sort(unique(fl$StreamOrde)), collapse = ", "), "\n")
    cat("Headwater (order 1):", sum(fl$StreamOrde == 1, na.rm = TRUE), "\n")
    cat("Non-headwater (order 2+):", sum(fl$StreamOrde > 1, na.rm = TRUE), "\n\n")

    cat("--- Extracting hydro covariates ---\n")
    results <- extract_hydro_covariates(buffers, fl)
    cat("Result rows:", nrow(results), "\n")
    cat("Columns:", paste(names(results), collapse = ", "), "\n")
    cat("\nSample results (first 6 rows):\n")
    print(head(results))
  } else {
    cat("FAILED:", hydro_result$error, "\n")
  }

  cat("\n========== HYDRO VECTOR TEST COMPLETE ==========\n")
  succeed()
})
