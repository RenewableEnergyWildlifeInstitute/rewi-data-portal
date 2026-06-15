# Test NHDPlus HR hydrography fetch and extraction
local({ f <- tryCatch(normalizePath(sys.frame(1)$ofile), error = function(e) NULL); if (!is.null(f)) setwd(normalizePath(file.path(dirname(f), "../.."))) })
source("src/extraction-logic.R")

cat("\n========== HYDRO VECTOR TEST ==========\n\n")

features <- ingest_features("data/example/test_poly.kml", "test_poly.kml")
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
