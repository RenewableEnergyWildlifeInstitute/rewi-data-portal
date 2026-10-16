# Converted from tests/integration/test_cec_landcover.R (the pre-package script runner).
# The original printed progress with cat() and asserted with stopifnot();
# both are kept, so an assertion failure fails this test.

test_that("integration: cec_landcover", {
  skip_if_no_network()
  # =============================================================================
  # Integration test — CEC NALCMS 2020 land-cover module (src/modules/cec_landcover.R)
  # =============================================================================
  #
  # Run from the project root (so .Rprofile activates renv and the module is
  # auto-sourced by src/extraction-logic.R):
  #   Rscript tests/integration/test_cec_landcover.R
  #
  # Two parts:
  #   A. LIVE source — ingest data/example/test_poly.kml (western NC), build the
  #      400/1600/3000/12000 m buffers, use the 12 km buffer as the AOI, call
  #      fetch_cec_landcover() and (when it returns a raster) the extract funcs.
  #      Prints SKIP if offline OR if no CEC source covers the AOI (the verified
  #      NRCan datacube COG is Canada-only; the NC AOI is outside its extent — see
  #      the module header). This is expected and does NOT fail the test.
  #   B. OFFLINE deterministic validation — exercises the SAME public extract
  #      functions against a synthetic EPSG:5070 30 m NALCMS-coded raster covering
  #      the NC buffers, so the class-area / aggregate / dominance MATH is verified
  #      regardless of network coverage. This part must PASS.
  # =============================================================================

  suppressMessages({
    library(sf); library(terra); library(dplyr)
  })

  # --- locate + source the pipeline (module auto-sourced from src/modules) -----
  sf::sf_use_s2(FALSE)

  EXPECTED_V_COLS   <- paste0("V", 1:19)
  EXPECTED_AGG_COLS <- c("conifer", "deciduous", "mixf", "forest",
                         "shrub", "grass", "barren", "crop", "agricgrass")
  DOM_ALLOWED       <- c("forest", "agricgrass", "shrub", "barren", "urban", "mixed")

  failures <- character(0)
  check <- function(cond, msg) {
    if (isTRUE(cond)) {
      cat("  PASS: ", msg, "\n", sep = "")
    } else {
      cat("  FAIL: ", msg, "\n", sep = "")
      failures <<- c(failures, msg)
    }
  }

  # ---------------------------------------------------------------------------
  # Ingest + buffers (shared by both parts)
  # ---------------------------------------------------------------------------
  cat("== Ingesting data/example/test_poly.kml ==\n")
  feats <- ingest_features(example_file("test_poly.kml"))
  stopifnot(!is.null(feats), nrow(feats) > 0)
  cat("  ", nrow(feats), " feature(s) ingested.\n", sep = "")

  SCALES  <- c(400, 1600, 3000, 12000)
  buffers <- generate_buffers(feats, SCALES)
  aoi     <- buffers[[as.character(max(SCALES))]]   # 12 km buffer = AOI

  # ---------------------------------------------------------------------------
  # PART A — LIVE source (SKIP-tolerant)
  # ---------------------------------------------------------------------------
  cat("\n== PART A: live CEC NALCMS source ==\n")
  fetch <- tryCatch(fetch_cec_landcover(aoi),
                    error = function(e) list(raster = NULL, error = conditionMessage(e)))

  if (is.null(fetch$raster)) {
    cat("  SKIP: no live CEC NALCMS raster for this AOI",
        if (!is.null(fetch$error)) paste0(" (", fetch$error, ")") else "", "\n", sep = "")
    cat("  (Expected for the western-NC test AOI: the verified windowed COG is\n")
    cat("   Canada-only. This does not fail the test — see module header.)\n")
  } else {
    cat("  Live raster obtained — validating full pipeline on real data.\n")
    long_live <- extract_cec_covariates(buffers, fetch$raster)
    dom_live  <- extract_cec_dominant(buffers, fetch$raster)

    check(!is.null(long_live) && all(c("uid", "buffer_scale") %in% names(long_live)),
          "live long df has uid + buffer_scale")
    check(!is.null(long_live) && all(EXPECTED_V_COLS %in% names(long_live)),
          "live long df has V1..V19")
    check(!is.null(long_live) && all(EXPECTED_AGG_COLS %in% names(long_live)),
          "live long df has all aggregate columns")

    # Per-feature per-buffer: sum(V1..V19) approximates the buffer polygon area.
    ok_area <- TRUE
    for (i in seq_len(nrow(long_live))) {
      s   <- as.character(long_live$buffer_scale[i])
      u   <- long_live$uid[i]
      bp  <- buffers[[s]][buffers[[s]]$uid == u, ]
      if (nrow(bp) == 0) next
      poly_ha <- as.numeric(sf::st_area(sf::st_transform(bp, 5070))) / 1e4
      sum_ha  <- sum(as.numeric(long_live[i, EXPECTED_V_COLS]), na.rm = TRUE)
      if (poly_ha > 0 && abs(sum_ha - poly_ha) / poly_ha > 0.05) ok_area <- FALSE
    }
    check(ok_area, "live: sum(V1..V19) ~= buffer area (within 5%)")
    check(!is.null(dom_live) && all(c("uid", "landcover") %in% names(dom_live)),
          "live dominant df has uid + landcover")
    cat("  --- live long df (head) ---\n"); print(utils::head(long_live))
    cat("  --- live dominant df ---\n");    print(dom_live)
  }

  # ---------------------------------------------------------------------------
  # PART B — OFFLINE deterministic validation on a synthetic NALCMS raster
  # ---------------------------------------------------------------------------
  cat("\n== PART B: offline validation on synthetic NALCMS raster ==\n")

  # Build a 30 m EPSG:5070 raster covering the 12 km buffer extent, filled with
  # class codes 1..19 in a repeating pattern (every cell is a valid class, so
  # sum(V1..V19) equals the masked cell area exactly).
  aoi_5070 <- sf::st_transform(aoi, 5070)
  e  <- terra::ext(terra::vect(aoi_5070))
  e  <- terra::ext(e[1] - 300, e[2] + 300, e[3] - 300, e[4] + 300)  # small pad
  rs <- terra::rast(e, resolution = 30, crs = "EPSG:5070")
  set.seed(42)
  terra::values(rs) <- sample(1:19, size = terra::ncell(rs), replace = TRUE)
  names(rs) <- "cec_landcover"
  cat("  Synthetic raster: ", ncol(rs), "x", nrow(rs), " cells @ 30 m EPSG:5070\n", sep = "")

  long_syn <- extract_cec_covariates(buffers, rs)
  dom_syn  <- extract_cec_dominant(buffers, rs)

  check(!is.null(long_syn) && all(c("uid", "buffer_scale") %in% names(long_syn)),
        "synthetic long df has uid + buffer_scale")
  check(all(EXPECTED_V_COLS %in% names(long_syn)),   "synthetic long df has V1..V19")
  check(all(EXPECTED_AGG_COLS %in% names(long_syn)), "synthetic long df has all aggregate columns")
  check(setequal(names(long_syn), c("uid", "buffer_scale", EXPECTED_V_COLS, EXPECTED_AGG_COLS)),
        "synthetic long df has EXACTLY the contracted columns (no buffer suffixes)")
  check(nrow(long_syn) == nrow(feats) * length(SCALES),
        "synthetic long df has one row per feature x buffer scale")

  # Aggregate identities.
  agg_ok <- all(
    abs(long_syn$forest    - rowSums(long_syn[, paste0("V", 1:6)]))       < 1e-6,
    abs(long_syn$conifer   - rowSums(long_syn[, paste0("V", 1:2)]))       < 1e-6,
    abs(long_syn$deciduous - rowSums(long_syn[, paste0("V", 3:5)]))       < 1e-6,
    abs(long_syn$mixf      - long_syn$V6)                                  < 1e-6,
    abs(long_syn$shrub     - rowSums(long_syn[, paste0("V", 7:8)]))       < 1e-6,
    abs(long_syn$grass     - rowSums(long_syn[, paste0("V", 9:10)]))      < 1e-6,
    abs(long_syn$barren    - rowSums(long_syn[, paste0("V", c(11,12,13,16))])) < 1e-6,
    abs(long_syn$crop      - long_syn$V15)                                 < 1e-6,
    abs(long_syn$agricgrass - rowSums(long_syn[, paste0("V", c(9,10,15))])) < 1e-6
  )
  check(agg_ok, "synthetic: every aggregate equals its class-code sum")

  # Rigorous accounting: because every synthetic cell is a valid class 1..19,
  # sum(V1..V19) must EXACTLY equal the masked cell-count area terra sees for the
  # buffer (proves each cell is counted once, none dropped or double-counted).
  cell_ha  <- prod(terra::res(rs)) / 1e4
  count_ok <- TRUE
  for (i in seq_len(nrow(long_syn))) {
    s  <- as.character(long_syn$buffer_scale[i])
    u  <- long_syn$uid[i]
    bp <- buffers[[s]][buffers[[s]]$uid == u, ]
    rc <- terra::mask(terra::crop(rs, terra::vect(bp)), terra::vect(bp))
    n_cells  <- terra::global(!is.na(rc), "sum", na.rm = TRUE)[1, 1]
    expect_ha <- n_cells * cell_ha
    sum_ha    <- sum(as.numeric(long_syn[i, EXPECTED_V_COLS]))
    if (abs(sum_ha - expect_ha) > 1e-6) count_ok <- FALSE
  }
  check(count_ok, "synthetic: sum(V1..V19) == masked cell-count area exactly (complete accounting)")

  # Scale-aware "~= buffer area" sanity: cell-centre masking of a small polygon
  # against 30 m cells has O(cell/radius) discretization error, so the tolerance
  # widens for tighter buffers. Verifies the raster faithfully spans the buffer.
  area_ok <- TRUE; worst <- 0
  for (i in seq_len(nrow(long_syn))) {
    s   <- as.numeric(long_syn$buffer_scale[i])
    u   <- long_syn$uid[i]
    bp  <- buffers[[as.character(s)]][buffers[[as.character(s)]]$uid == u, ]
    poly_ha <- as.numeric(sf::st_area(sf::st_transform(bp, 5070))) / 1e4
    sum_ha  <- sum(as.numeric(long_syn[i, EXPECTED_V_COLS]))
    rel <- abs(sum_ha - poly_ha) / poly_ha
    worst <- max(worst, rel)
    tol <- max(0.03, 4 * 30 / s)   # ~cell/radius band; e.g. 30% @400 m, 3% @12 km
    if (rel > tol) area_ok <- FALSE
  }
  check(area_ok, sprintf("synthetic: sum(V1..V19) ~= buffer polygon area (scale-aware; worst %.2f%%)", worst * 100))

  # Dominant class.
  check(!is.null(dom_syn) && all(c("uid", "landcover") %in% names(dom_syn)),
        "synthetic dominant df has uid + landcover")
  check(nrow(dom_syn) == nrow(feats), "synthetic dominant df has one row per feature")
  check(all(dom_syn$landcover %in% DOM_ALLOWED),
        "synthetic dominant landcover values are in the allowed set")

  cat("  --- synthetic long df (head) ---\n"); print(utils::head(long_syn))
  cat("  --- synthetic dominant df ---\n");    print(dom_syn)

  # ---------------------------------------------------------------------------
  # Summary
  # ---------------------------------------------------------------------------
  cat("\n== SUMMARY ==\n")
  for (f in failures) cat("  - ", f, "\n", sep = "")
  expect_length(failures, 0)
  succeed()
})
