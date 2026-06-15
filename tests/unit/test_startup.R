# Test startup time and lazy loading
local({ f <- tryCatch(normalizePath(sys.frame(1)$ofile), error = function(e) NULL); if (!is.null(f)) setwd(normalizePath(file.path(dirname(f), "../.."))) })

t0 <- Sys.time()
source("src/extraction-logic.R")
t1 <- Sys.time()
cat("Source time:", round(difftime(t1, t0, units = "secs"), 2), "s\n")
cat("Country cache is NULL (lazy):", is.null(.country_boundaries_cache), "\n")

t2 <- Sys.time()
b <- get_country_boundaries()
t3 <- Sys.time()
cat("First get_country_boundaries():", round(difftime(t3, t2, units = "secs"), 2), "s\n")
cat("Country cache populated:", !is.null(.country_boundaries_cache), "\n")

t4 <- Sys.time()
b2 <- get_country_boundaries()
t5 <- Sys.time()
cat("Second get_country_boundaries():", round(difftime(t5, t4, units = "secs"), 4), "s\n")

cat("\n--- Quick pipeline test ---\n")
features <- ingest_features("data/example/test_poly.kml", "test_poly.kml")
buffers <- generate_buffers(features, c(0, 1000))
pf <- fetch_raster_snippet(buffers[["1000"]], "elevation", resolution = 30)
if (!is.null(pf$raster)) {
  res <- extract_covariates(buffers, pf$raster, "elevation")
  cat("Extraction OK:", nrow(res), "rows\n")
}

lsm_ids <- c("lsm_l_shdi", "lsm_c_pland")
pf_lc <- fetch_raster_snippet(buffers[["1000"]], "landcover", resolution = 30)
if (!is.null(pf_lc$raster)) {
  lsm_res <- extract_landscape_metrics(buffers, pf_lc$raster, "landcover",
                                        metric_ids = lsm_ids)
  cat("LSM extraction OK:", nrow(lsm_res), "rows,", ncol(lsm_res) - 2, "metric cols\n")
}
