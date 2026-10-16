# Converted from tests/integration/test_proximity.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: proximity", {
  skip_if_no_network()
  # Test proximity-flag predictor module (coastal / Glakes20km)
  #
  # Per-feature SCALAR contract: extract_proximity_covariates(features) returns
  # one row per uid with character "yes"/"no" flags and NO buffer_scale column.
  # The western-NC example is far inland, so both flags should be "no".
  #
  # Prints SKIP and exits cleanly if the Natural Earth layers can't be fetched
  # (offline), so the suite doesn't hard-fail without network.
  cat("\n========== PROXIMITY FLAGS TEST ==========\n\n")

  features <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("Features ingested:", nrow(features), "\n")

  results <- extract_proximity_covariates(features)

  cat("\n--- Results ---\n")
  print(results)

  # Offline detection: coastline unavailable => coastal is all NA.
  if (all(is.na(results$coastal))) {
    cat("\nSKIP: coastline layer unavailable (offline?) — cannot validate.\n")
    cat("\n========== PROXIMITY FLAGS TEST COMPLETE (SKIPPED) ==========\n")
  } else {
    # --- Assertions ---
    stopifnot("expected 7 rows" = nrow(results) == 7)
    stopifnot("coastal column present" = "coastal" %in% names(results))
    stopifnot("Glakes20km column present" = "Glakes20km" %in% names(results))
    stopifnot("no buffer_scale column" = !("buffer_scale" %in% names(results)))
    stopifnot("uid column present" = "uid" %in% names(results))

    valid_vals <- function(x) all(x[!is.na(x)] %in% c("yes", "no"))
    stopifnot("coastal values in {yes,no}" = valid_vals(results$coastal))
    stopifnot("Glakes20km values in {yes,no}" = valid_vals(results$Glakes20km))

    # Western NC (~ -83.3, 35.15) is far inland from both the coast and Great Lakes.
    stopifnot("western NC coastal expected 'no'" = all(results$coastal == "no"))
    if (!all(is.na(results$Glakes20km))) {
      stopifnot("western NC Glakes20km expected 'no'" = all(results$Glakes20km == "no"))
    } else {
      cat("NOTE: Great Lakes layer unavailable — Glakes20km is NA (degraded).\n")
    }

    cat("\nAll assertions passed.\n")
    cat("\n========== PROXIMITY FLAGS TEST COMPLETE ==========\n")
  }
  succeed()
})
