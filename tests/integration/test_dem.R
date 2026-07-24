# Integration test for the DEM-METRICS predictor module
# Uses the example KML file (7 MULTIPOLYGON features in western NC).
#
# facearea_ha is pure geometry and MUST work offline. elevation / ruggedIndx
# require the 3DEP DEM endpoint; when offline those checks print SKIP.

local({ f <- tryCatch(normalizePath(sys.frame(1)$ofile), error = function(e) NULL); if (!is.null(f)) setwd(normalizePath(file.path(dirname(f), "../.."))) })
source("src/extraction-logic.R")
source("src/modules/dem.R")

cat("\n========== DEM-METRICS MODULE TEST ==========\n\n")

cat("--- Phase 1: Feature Ingestion ---\n")
kml_path <- "data/example/test_poly.kml"
features <- ingest_features(kml_path, basename(kml_path))
stopifnot(!is.null(features))
cat("  Features loaded:", nrow(features), "\n")
cat("  CRS:", st_crs(features)$input, "\n\n")

cat("--- Phase 2: extract_dem_covariates() ---\n")
res <- extract_dem_covariates(features)
cat("\n  Result:\n")
print(res)
cat("\n")

# --- structural assertions (offline-safe) ---------------------------------
cat("--- Assertions ---\n")
stopifnot(is.data.frame(res))
stopifnot(nrow(res) == 7)
stopifnot(all(c("uid", "elevation", "ruggedIndx", "facearea_ha") %in% names(res)))
stopifnot(!("buffer_scale" %in% names(res)))
stopifnot(length(unique(res$uid)) == 7)
cat("  PASS: 7 rows, columns present, no buffer_scale, uids unique.\n")

# facearea_ha must be positive & non-NA even offline (pure geometry).
stopifnot(all(!is.na(res$facearea_ha)))
stopifnot(all(res$facearea_ha > 0))
cat("  PASS: facearea_ha all non-NA and positive (offline-safe).\n")
cat("  facearea_ha values (ha):", paste(round(res$facearea_ha, 3), collapse = ", "), "\n\n")

# --- network-dependent checks --------------------------------------------
cat("--- Network-dependent checks (elevation / ruggedIndx) ---\n")
if (all(is.na(res$elevation))) {
  cat("  SKIP: elevation all NA — DEM endpoint unavailable (offline?).\n")
  cat("        facearea_ha still populated, so partial success confirmed.\n")
} else {
  ev <- res$elevation[!is.na(res$elevation)]
  cat("  elevation values (m):", paste(round(res$elevation, 1), collapse = ", "), "\n")
  cat("  ruggedIndx values:  ", paste(round(res$ruggedIndx, 3), collapse = ", "), "\n")
  # Western NC: plausibly hundreds to ~2000 m.
  if (all(ev > 0 & ev < 3000)) {
    cat("  PASS: elevation plausible for western NC (0-3000 m).\n")
  } else {
    cat("  WARN: elevation outside expected 0-3000 m range.\n")
  }
  stopifnot(all(res$ruggedIndx[!is.na(res$ruggedIndx)] >= 0))
  cat("  PASS: ruggedIndx non-negative.\n")
}

cat("\n--- Deferred stub: extract_ridge_valley() ---\n")
rv <- extract_ridge_valley(features)
print(rv)
stopifnot(nrow(rv) == 7)
stopifnot(all(c("uid", "ridges50km", "valley50km") %in% names(rv)))
stopifnot(all(is.na(rv$ridges50km)), all(is.na(rv$valley50km)))
cat("  PASS: ridges50km / valley50km returned as NA (deferred stub).\n")

cat("\n========== TEST COMPLETE ==========\n")
