# Converted from tests/unit/test_pivot_wide.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("unit: pivot_wide", {
  # Test the LONG -> WIDE reshape used at the CSV export boundary.
  # Asserts one row per uid, per-buffer metrics get [metric]_[buffer] columns,
  # and footprint (scale 0) metrics stay unsuffixed, with values in the right cells.
  cat("\n========== PIVOT WIDE TEST ==========\n\n")

  # Synthetic long df: 2 uids x buffers {0, 400, 1600}, 2 metric columns.
  #   metric_a — a per-buffer metric (values at scale > 0, NA at footprint)
  #   metric_b — a footprint scalar (value at scale 0, NA at scale > 0)
  long_df <- data.frame(
    uid          = c("A", "A", "A", "B", "B", "B"),
    buffer_scale = c(0, 400, 1600, 0, 400, 1600),
    metric_a     = c(NA, 1, 2, NA, 3, 4),
    metric_b     = c(10, NA, NA, 20, NA, NA),
    stringsAsFactors = FALSE
  )

  wide <- pivot_results_wide(long_df)

  cat("Wide columns:", paste(names(wide), collapse = ", "), "\n")
  cat("Rows:", nrow(wide), "\n\n")

  # (a) exactly 2 rows (one per uid)
  stopifnot(nrow(wide) == 2)
  stopifnot(setequal(wide$uid, c("A", "B")))
  cat("PASS: one row per uid\n")

  # id_col first
  stopifnot(names(wide)[1] == "uid")

  # (b) scale > 0 metric produced metric_a_400 and metric_a_1600
  stopifnot(all(c("metric_a_400", "metric_a_1600") %in% names(wide)))
  cat("PASS: per-buffer metric produced metric_a_400 and metric_a_1600\n")

  # (c) scale 0 metric produced an unsuffixed column (never metric_b_0)
  stopifnot("metric_b" %in% names(wide))
  stopifnot(!("metric_b_0" %in% names(wide)))
  cat("PASS: footprint metric produced unsuffixed metric_b (no metric_b_0)\n")

  # (d) values land in the right cells
  row_a <- wide[wide$uid == "A", ]
  row_b <- wide[wide$uid == "B", ]
  stopifnot(row_a$metric_a_400  == 1)
  stopifnot(row_a$metric_a_1600 == 2)
  stopifnot(row_a$metric_b      == 10)
  stopifnot(row_b$metric_a_400  == 3)
  stopifnot(row_b$metric_a_1600 == 4)
  stopifnot(row_b$metric_b      == 20)
  cat("PASS: values landed in the correct cells\n")

  # csv_column_name seam behaves as documented
  stopifnot(csv_column_name("elevation_mean") == "elevation_mean")
  stopifnot(csv_column_name("elevation_mean", 400) == "elevation_mean_400")
  cat("PASS: csv_column_name naming seam\n")

  cat("\n========== PIVOT WIDE TEST COMPLETE ==========\n")
  succeed()
})
