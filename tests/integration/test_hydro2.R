# Quick check of non-zero hydro results
local({ f <- tryCatch(normalizePath(sys.frame(1)$ofile), error = function(e) NULL); if (!is.null(f)) setwd(normalizePath(file.path(dirname(f), "../.."))) })
source("src/extraction-logic.R")

features <- ingest_features("data/example/test_poly.kml", "test_poly.kml")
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
