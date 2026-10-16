# Converted from tests/integration/test_climate.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: climate", {
  skip_if_no_network()
  # Integration test — Climate (CHELSA v2.1) covariate extraction
  # Hits the CHELSA v2.1 GeoTIFFs over /vsicurl/. Prints SKIP if offline /
  # vsicurl is unavailable rather than failing.
  #
  # Run from the project root so .Rprofile activates renv:
  #   Rscript tests/integration/test_climate.R

  # Set wd to project root whether run via Rscript or source().
  cat("\n========== CLIMATE (CHELSA) TEST ==========\n\n")

  # --- Quick reachability probe: SKIP gracefully if the source is unreachable ---
  chelsa_reachable <- tryCatch({
    suppressWarnings({
      url <- chelsa_climate_url("pr", 1)
      r <- terra::rast(paste0("/vsicurl/", url))
      !is.null(r) && terra::ncol(r) > 0
    })
  }, error = function(e) {
    cat("  Probe error:", conditionMessage(e), "\n")
    FALSE
  })

  if (!isTRUE(chelsa_reachable)) {
    cat("SKIP — CHELSA /vsicurl endpoint unreachable (offline or blocked).\n")
    cat("\n========== CLIMATE TEST SKIPPED ==========\n")
    skip("network source unavailable")
  }

  cat("--- Phase 1: Feature ingestion ---\n")
  feats <- ingest_features(example_file("test_poly.kml"), "test_poly.kml")
  cat("  Features:", nrow(feats), "\n\n")

  cat("--- Phase 2: Climate extraction (months 1 & 7; vars pr, t, w) ---\n")
  res <- extract_climate_covariates(feats, months = c(1, 7),
                                    variables = c("pr", "t", "w"))

  cat("\n--- Result ---\n")
  print(res)

  cat("\n--- Assertions ---\n")
  expected_cols <- c("pr_01", "pr_07", "t_01", "t_07", "w_01", "w_07")
  failures <- character(0)

  if (nrow(res) != 7) {
    failures <- c(failures, paste0("expected 7 rows, got ", nrow(res)))
  }

  missing_cols <- setdiff(expected_cols, names(res))
  if (length(missing_cols) > 0) {
    failures <- c(failures, paste0("missing columns: ",
                                   paste(missing_cols, collapse = ", ")))
  }

  # Plausible, non-NA values for each expected column.
  for (col in intersect(expected_cols, names(res))) {
    v <- res[[col]]
    if (all(is.na(v))) {
      failures <- c(failures, paste0(col, ": all NA"))
    } else if (any(!is.finite(v[!is.na(v)]))) {
      failures <- c(failures, paste0(col, ": non-finite values present"))
    }
  }

  if (length(failures) == 0) {
    cat("  PASS — 7 rows; columns ", paste(expected_cols, collapse = ", "),
        " present with plausible non-NA values.\n", sep = "")
    cat("\n  Value ranges (physical units: pr mm/month, t degC, w m/s):\n")
    for (col in expected_cols) {
      v <- res[[col]]
      cat(sprintf("    %-6s min=%.1f  mean=%.1f  max=%.1f\n",
                  col, min(v, na.rm = TRUE), mean(v, na.rm = TRUE),
                  max(v, na.rm = TRUE)))
    }
    cat("\n========== CLIMATE TEST PASSED ==========\n")
  } else {
    cat("  FAIL:\n")
    for (f in failures) cat("    - ", f, "\n", sep = "")
    cat("\n========== CLIMATE TEST FAILED ==========\n")
    stop("integration checks failed")
  }
  succeed()
})
