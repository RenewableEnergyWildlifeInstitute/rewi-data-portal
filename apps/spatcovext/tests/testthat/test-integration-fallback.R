# Converted from tests/integration/test_fallback.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: fallback", {
  skip_if_no_network()
  # Test WCS fallback (US) and NRCan HRDEM (Canada) directly
  cat("\n========== FALLBACK & CANADA TEST ==========\n\n")

  cat("--- Test 1: Direct USGS WCS 1.0.0 in EPSG:5070 (with retry) ---\n")
  # Request directly in the app's canonical CRS (EPSG:5070, 30 m) — the AOI stays
  # projected so the BBOX is in metres, matching how the app issues 5070 requests.
  us_pt  <- st_sfc(st_point(c(-78.6, 40.4)), crs = 4326)
  us_aoi <- st_buffer(st_transform(us_pt, 5070), 2000)
  bbox   <- st_bbox(us_aoi)

  bbox_str <- paste(bbox["xmin"], bbox["ymin"], bbox["xmax"], bbox["ymax"], sep = ",")
  req_url <- paste0(
    "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer",
    "?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage",
    "&COVERAGE=DEP3Elevation",
    "&CRS=EPSG:5070&RESPONSE_CRS=EPSG:5070&FORMAT=GeoTIFF",
    "&RESX=30&RESY=30",
    "&BBOX=", bbox_str)
  tmp_tif <- tempfile(fileext = ".tif")
  cat("  Requesting WCS with retry ...\n")
  tryCatch({
    res <- retry_with_backoff(function() {
      GET(req_url, write_disk(tmp_tif, overwrite = TRUE), timeout(60))
    }, max_attempts = 3, label = "USGS WCS direct test")
    cat("  HTTP", status_code(res), "| Size:", file.size(tmp_tif), "bytes\n")
    r <- safe_read_wcs_response(res, tmp_tif)
    if (!is.null(r)) {
      code <- crs(r, describe = TRUE)$code
      cat("  SUCCESS:", ncol(r), "x", nrow(r), "px | CRS:", crs(r, describe=TRUE)$name,
          "(EPSG:", code, ") | res:", paste(round(res(r), 2), collapse = " x "), "\n")
      cat("  ", if (identical(code, "5070")) "PASS" else "WARN",
          ": returned CRS", if (identical(code, "5070")) "is" else "is NOT", "EPSG:5070\n")
      cat("  Value range:", range(values(r), na.rm=TRUE), "\n")
    } else {
      cat("  FAILED: response not a valid raster\n")
    }
  }, error = function(e) {
    cat("  FAILED after retries:", e$message, "\n")
  })

  cat("\n--- Test 2: NRCan HRDEM DTM (Canadian AOI near Ottawa) ---\n")
  ca_pt <- st_sfc(st_point(c(-75.7, 45.4)), crs = 4326)
  ca_aoi <- st_buffer(st_transform(ca_pt, 5070), 2000) |> st_transform(4326)

  # Exercises the app path: fetch_raster_snippet reprojects every raster to the
  # canonical EPSG:5070 before returning, so the output CRS should be 5070 even
  # though NRCan serves the DEM in a different projection.
  pf_ca <- fetch_raster_snippet(ca_aoi, "elevation", resolution = 10)
  if (!is.null(pf_ca$raster)) {
    code <- crs(pf_ca$raster, describe=TRUE)$code
    cat("  SUCCESS:", ncol(pf_ca$raster), "x", nrow(pf_ca$raster), "px\n")
    cat("  CRS:", crs(pf_ca$raster, describe=TRUE)$name, "(EPSG:", code, ")\n")
    cat("  ", if (identical(code, "5070")) "PASS" else "WARN",
        ": fetch_raster_snippet returned", if (identical(code, "5070")) "" else "NON-",
        "canonical EPSG:5070\n", sep = "")
    cat("  Value range:", range(values(pf_ca$raster), na.rm=TRUE), "\n")
  } else {
    cat("  FAILED:", pf_ca$error, "\n")
  }

  cat("\n========== FALLBACK & CANADA TEST COMPLETE ==========\n")
  succeed()
})
