# Standard testthat entry point (R CMD check runs this).
#
# From apps/spatcovext/:
#   Rscript -e 'testthat::test_local()'                       # offline suite
#   REWICOV_NETWORK_TESTS=true Rscript -e 'testthat::test_local()'
#
# Integration and API tests (test-integration-*.R, test-api-*.R) and the unit
# tests that download rasters skip unless REWICOV_NETWORK_TESTS=true, because
# they hit live USGS/NRCan/CHELSA/NHD services.
library(testthat)
library(rewicov)

test_check("rewicov")
