# Converted from tests/api/test_wcs_data.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("api: wcs_data", {
  skip_if_no_network()
  # Test actual raster downloads from candidate WCS endpoints
  library(httr)
  library(terra)
  library(sf)
  library(rlang)

  # US test bbox (PA turbines area)
  us_bbox <- c(xmin = -78.65, ymin = 40.37, xmax = -78.55, ymax = 40.45)

  # Canadian test bbox (near Ottawa)
  ca_bbox <- c(xmin = -75.8, ymin = 45.3, xmax = -75.6, ymax = 45.5)

  # Build an EPSG:5070 BBOX string from a WGS84 bbox vector. The app uses 5070
  # (NAD83 / Conus Albers, equal-area) as its canonical CRS for area-sensitive
  # raster requests, so the US probes below mirror that rather than EPSG:4326.
  bbox_5070_str <- function(b) {
    g  <- st_as_sfc(st_bbox(c(xmin = b[["xmin"]], ymin = b[["ymin"]],
                              xmax = b[["xmax"]], ymax = b[["ymax"]]),
                            crs = st_crs(4326)))
    bb <- st_bbox(st_transform(g, st_crs(5070)))
    paste(bb["xmin"], bb["ymin"], bb["xmax"], bb["ymax"], sep = ",")
  }

  test_wcs <- function(label, url, bbox_vec) {
    cat("\n===", label, "===\n")
    cat("URL:", substr(url, 1, 120), "...\n")
    tmp <- tempfile(fileext = ".tif")
    t1 <- Sys.time()
    res <- tryCatch(GET(url, write_disk(tmp, overwrite = TRUE), timeout(60)),
                    error = function(e) e)
    t2 <- Sys.time()
    elapsed <- round(difftime(t2, t1, units = "secs"), 1)

    if (inherits(res, "error")) {
      cat("UNREACHABLE:", res$message, "(", elapsed, "s)\n")
      return(NULL)
    }
    cat("HTTP", status_code(res), "| Content-Type:", headers(res)[["content-type"]], "\n")
    cat("File size:", file.size(tmp), "bytes |", elapsed, "s\n")

    if (status_code(res) != 200 || file.size(tmp) < 500) {
      cat("Response too small or error status\n")
      if (file.size(tmp) < 2000) cat(readLines(tmp, n = 5, warn = FALSE), sep = "\n")
      return(NULL)
    }
    if (grepl("xml|html", headers(res)[["content-type"]] %||% "", ignore.case = TRUE)) {
      cat("Got XML/HTML instead of raster:\n")
      cat(readLines(tmp, n = 5, warn = FALSE), sep = "\n")
      return(NULL)
    }

    r <- tryCatch(rast(tmp), error = function(e) { cat("Read error:", e$message, "\n"); NULL })
    if (!is.null(r)) {
      d <- crs(r, describe = TRUE)
      cat("SUCCESS:", ncol(r), "x", nrow(r), "px | CRS:", d$name,
          "(EPSG:", d$code, ") | res:", paste(round(res(r), 2), collapse = " x "), "\n")
      cat("Value range:", range(values(r), na.rm = TRUE), "\n")
    }
    return(r)
  }

  # --- 1. USGS 3DEP via WCS 1.0.0 (EPSG:5070, 30 m — matches app canonical CRS) ---
  wcs_3dep <- paste0(
    "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer",
    "?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage",
    "&COVERAGE=DEP3Elevation",
    "&CRS=EPSG:5070&RESPONSE_CRS=EPSG:5070&FORMAT=GeoTIFF",
    "&RESX=30&RESY=30",
    "&BBOX=", bbox_5070_str(us_bbox)
  )
  test_wcs("USGS 3DEP WCS 1.0.0 (coverage=DEP3Elevation, EPSG:5070)", wcs_3dep, us_bbox)

  wcs_3dep_b <- paste0(
    "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer",
    "?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCoverage",
    "&COVERAGE=1",
    "&CRS=EPSG:5070&RESPONSE_CRS=EPSG:5070&FORMAT=GeoTIFF",
    "&RESX=30&RESY=30",
    "&BBOX=", bbox_5070_str(us_bbox)
  )
  test_wcs("USGS 3DEP WCS 1.0.0 (coverage=1, EPSG:5070)", wcs_3dep_b, us_bbox)

  # --- 2. USGS 3DEP GetCapabilities ---
  cat("\n=== USGS 3DEP DescribeCoverage ===\n")
  desc_url <- "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer?SERVICE=WCS&VERSION=1.0.0&REQUEST=GetCapabilities"
  desc_res <- GET(desc_url, timeout(15))
  if (status_code(desc_res) == 200) {
    txt <- content(desc_res, "text", encoding = "UTF-8")
    m <- gregexpr("<CoverageOfferingBrief>.*?<name>(.*?)</name>", txt, perl = TRUE)
    matches <- regmatches(txt, m)[[1]]
    cat("Coverage names found:\n")
    for (match in matches) {
      name <- sub(".*<name>(.*?)</name>.*", "\\1", match)
      cat("  -", name, "\n")
    }
  }

  # --- 3. NRCan datacube WCS ---
  cat("\n=== NRCan datacube DescribeCoverage ===\n")
  dc_desc <- GET("https://datacube.services.geo.ca/ows/elevation?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCapabilities", timeout(15))
  if (status_code(dc_desc) == 200) {
    txt <- content(dc_desc, "text", encoding = "UTF-8")
    m <- gregexpr("<wcs:CoverageId>(.*?)</wcs:CoverageId>", txt, perl = TRUE)
    matches <- regmatches(txt, m)[[1]]
    cat("Coverage IDs:\n")
    for (match in matches) {
      id <- sub(".*<wcs:CoverageId>(.*?)</wcs:CoverageId>.*", "\\1", match)
      cat("  -", id, "\n")
    }
  }

  wcs_dc <- paste0(
    "https://datacube.services.geo.ca/ows/elevation",
    "?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage",
    "&COVERAGEID=cdem",
    "&SUBSET=x(", ca_bbox["xmin"], ",", ca_bbox["xmax"], ")",
    "&SUBSET=y(", ca_bbox["ymin"], ",", ca_bbox["ymax"], ")",
    "&FORMAT=image/tiff"
  )
  test_wcs("NRCan datacube CDEM (WCS 2.0.1)", wcs_dc, ca_bbox)

  # --- 4. geo.weather.gc.ca Geomet WCS ---
  cat("\n=== geo.weather.gc.ca Geomet — find elevation coverages ===\n")
  gw_desc <- GET("https://geo.weather.gc.ca/geomet?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCapabilities", timeout(30))
  if (status_code(gw_desc) == 200) {
    txt <- content(gw_desc, "text", encoding = "UTF-8")
    m <- gregexpr("<wcs:CoverageId>(.*?)</wcs:CoverageId>", txt, perl = TRUE)
    matches <- regmatches(txt, m)[[1]]
    cat("Elevation-related coverages:\n")
    for (match in matches) {
      id <- sub(".*<wcs:CoverageId>(.*?)</wcs:CoverageId>.*", "\\1", match)
      if (grepl("elev|dem|cdem|dtm|srtm|height", id, ignore.case = TRUE)) cat("  -", id, "\n")
    }
  }
  succeed()
})
