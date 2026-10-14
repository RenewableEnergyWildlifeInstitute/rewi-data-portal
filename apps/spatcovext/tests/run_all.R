# Test runner for spatCovExt
#
# Usage (from project root):
#   Rscript tests/run_all.R              # run all suites
#   Rscript tests/run_all.R unit         # geometry/logic tests (fastest)
#   Rscript tests/run_all.R integration  # full pipeline tests (requires network + APIs)
#   Rscript tests/run_all.R api          # raw endpoint probes (requires network)
#
# All suites require network access. For pre-deploy validation, run 'api' first
# to confirm endpoint availability, then 'integration' for full pipeline checks.
#
# Exit code: 0 if all tests complete without error, 1 if any test errors.

args  <- commandArgs(trailingOnly = TRUE)
suite <- if (length(args)) args[1] else "all"

run_test <- function(path) {
  cat(sprintf("\n\n========== RUNNING: %s ==========\n", path))
  result <- tryCatch({
    source(path, local = new.env(parent = globalenv()))
    "PASS"
  }, error = function(e) {
    cat("ERROR:", conditionMessage(e), "\n")
    "FAIL"
  })
  invisible(result)
}

unit_tests        <- list.files("tests/unit",        pattern = "\\.R$", full.names = TRUE)
integration_tests <- list.files("tests/integration", pattern = "\\.R$", full.names = TRUE)
api_tests         <- list.files("tests/api",         pattern = "\\.R$", full.names = TRUE)

tests_to_run <- switch(suite,
  unit        = unit_tests,
  integration = integration_tests,
  api         = api_tests,
  all         = c(unit_tests, integration_tests, api_tests),
  { cat("Unknown suite '", suite, "'. Use: unit | integration | api | all\n"); quit(status = 1) }
)

if (length(tests_to_run) == 0) {
  cat("No tests found for suite:", suite, "\n")
  quit(status = 1)
}

results <- vapply(tests_to_run, run_test, character(1))

cat("\n\n========== SUMMARY ==========\n")
for (i in seq_along(results)) {
  cat(sprintf("  [%s] %s\n", results[[i]], tests_to_run[[i]]))
}

n_fail <- sum(results == "FAIL")
if (n_fail > 0) {
  cat(sprintf("\n%d of %d test(s) FAILED\n", n_fail, length(results)))
  quit(status = 1)
} else {
  cat(sprintf("\nAll %d test(s) passed\n", length(results)))
}
