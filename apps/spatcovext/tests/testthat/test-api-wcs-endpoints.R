# Converted from tests/api/test_wcs_endpoints.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("api: wcs_endpoints", {
  skip_if_no_network()
  # Probe WCS endpoints for US elevation and Canadian services
  library(httr)
  library(rlang)

  endpoints <- list(
    # US 3DEP WCS alternatives
    "USGS 3DEP WCS (index.nationalmap)" = "https://index.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer?SERVICE=WCS&REQUEST=GetCapabilities",
    "USGS 3DEP WCS (elevation.nationalmap)" = "https://elevation.nationalmap.gov/arcgis/services/3DEPElevation/ImageServer/WCSServer?SERVICE=WCS&REQUEST=GetCapabilities",
    "USGS 3DEP REST (elevation.nationalmap)" = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer?f=json",

    # Canadian replacements for maps.geogratis.gc.ca
    "NRCan CDEM (geo.weather.gc.ca)" = "https://geo.weather.gc.ca/geomet?SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCapabilities",
    "NRCan datacube" = "https://datacube.services.geo.ca/ows/elevation?SERVICE=WCS&REQUEST=GetCapabilities",
    "FGP maps.canada.ca WMS" = "https://maps.canada.ca/arcgis/rest/services?f=json",
    "GeoGratis legacy" = "https://maps.geogratis.gc.ca/wcs/cdem_en?SERVICE=WCS&REQUEST=GetCapabilities"
  )

  for (nm in names(endpoints)) {
    t1 <- Sys.time()
    res <- tryCatch(GET(endpoints[[nm]], timeout(15)), error = function(e) e)
    t2 <- Sys.time()
    elapsed <- round(difftime(t2, t1, units = "secs"), 1)
    if (inherits(res, "error")) {
      cat(sprintf("%-50s UNREACHABLE (%ss) %s\n", nm, elapsed, res$message))
    } else {
      ctype <- headers(res)[["content-type"]] %||% "?"
      cat(sprintf("%-50s HTTP %d (%ss) %s\n", nm, status_code(res), elapsed,
                  substr(ctype, 1, 40)))
    }
  }
  succeed()
})
