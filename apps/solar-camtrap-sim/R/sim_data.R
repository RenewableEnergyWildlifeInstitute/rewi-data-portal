# Data access for the solar camera-trap simulator.
#
# The app reads the Wildlife Evidence Warehouse only as wh_app (architecture.md
# 1.4 and 10.4): the fitted model's run metadata and released species in
# sim.*, landscape archetypes in covariates.*, and region outlines in
# core.us_state / core.bcr / core.ecoregion_l3. It never reads fact tables and
# never writes: wh_app sessions are read-only, which is why computed landscapes
# are cached on the local /cache volume instead (see sim_landscape.R).
#
# Every function degrades to NULL with a logged message, so a database outage
# shows a notice in the app rather than crashing the session.

#' Settings from the environment (compose sets these; tests override them)
sim_settings <- function() {
  year <- suppressWarnings(as.integer(Sys.getenv("REWI_SIM_NLCD_YEAR", "2021")))
  list(
    models_dir = Sys.getenv("REWI_MODELS_DIR", "/models"),
    # Developer/test fallbacks used only when no warehouse is configured.
    model_path = Sys.getenv("REWI_SIM_MODEL_PATH", ""),
    archetypes_path = Sys.getenv("REWI_SIM_ARCHETYPES_PATH", ""),
    nlcd_year = if (is.na(year)) 2021L else year,
    docs_url = Sys.getenv("REWI_SIM_DOCS_URL", "/docs/user/simulation/")
  )
}

#' Is a warehouse connection configured?
#'
#' REWI_WH_APP_URL is the contract (architecture.md 10.6); PGHOST alone also
#' counts so a developer can point libpq at an SSH tunnel.
db_configured <- function() {
  nzchar(Sys.getenv("REWI_WH_APP_URL")) || nzchar(Sys.getenv("PGHOST"))
}

#' Run `fun(con)` on a short-lived wh_app connection
#'
#' Connections are opened per call: the app queries the warehouse only at
#' session start and when a region is picked, so a pool would hold idle
#' backends for nothing.
with_db <- function(fun) {
  if (!db_configured()) return(NULL)
  con <- tryCatch(rewicov::rewi_db_connect("REWI_WH_APP_URL", "app-solar-sim"),
                  error = function(e) {
                    message("warehouse connection failed: ", conditionMessage(e))
                    NULL
                  })
  if (is.null(con)) return(NULL)
  on.exit(DBI::dbDisconnect(con), add = TRUE)
  tryCatch(fun(con), error = function(e) {
    message("warehouse query failed: ", conditionMessage(e))
    NULL
  })
}

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

#' The latest fitted run with an artifact
latest_model_run <- function(con) {
  run <- DBI::dbGetQuery(con, "
    SELECT run_id::text AS run_id, fitted_at, artifact_path,
           n_studies, n_owners, n_deployments, training_hash
      FROM sim.model_run
     WHERE artifact_path IS NOT NULL
     ORDER BY fitted_at DESC, run_id DESC
     LIMIT 1")
  if (nrow(run) == 0) NULL else as.list(run[1, ])
}

#' Species released for a run (sim.model_species.released = true)
released_species_db <- function(con, run_id) {
  rows <- DBI::dbGetQuery(con, "
    SELECT scientific_name
      FROM sim.model_species
     WHERE run_id::text = $1 AND released
     ORDER BY scientific_name", params = list(as.character(run_id)))
  as.character(rows$scientific_name)
}

#' Resolve an artifact path from the database, refusing anything outside
#' the models volume
#'
#' artifact_path is written by the r-batch job, but the app still treats it as
#' untrusted input: a path that escapes REWI_MODELS_DIR (via .. or a symlink)
#' or is not an .rds file is never read.
safe_artifact_path <- function(path, models_dir) {
  if (!is.character(path) || length(path) != 1 || is.na(path) || !nzchar(path)) {
    stop("model run has no artifact path")
  }
  if (!grepl("\\.rds$", path, ignore.case = TRUE)) stop("artifact is not an .rds file")
  root <- normalizePath(models_dir, mustWork = TRUE)
  full <- normalizePath(path, mustWork = TRUE)
  if (!startsWith(full, paste0(root, "/"))) {
    stop("artifact path is outside the models directory")
  }
  full
}

# Artifacts are read once per R process and shared by every session.
.artifact_cache <- new.env(parent = emptyenv())

cached_artifact <- function(key, loader) {
  if (!identical(.artifact_cache$key, key)) {
    art <- loader()
    if (!is.list(art) || is.null(art$fits) || is.null(art$design)) {
      stop("model artifact has an unexpected structure")
    }
    .artifact_cache$artifact <- art
    .artifact_cache$key <- key
  }
  .artifact_cache$artifact
}

#' The model the app should use now, with the species it may show
#'
#' With a warehouse: the newest sim.model_run, its artifact from the models
#' volume, and species released both in the artifact and in sim.model_species.
#' Without one (development and tests): REWI_SIM_MODEL_PATH, with the release
#' rule as recorded in the artifact.
#'
#' @return list(artifact, run, released, source) or list(error = message)
current_model <- function(settings = sim_settings()) {
  result <- tryCatch({
    if (db_configured()) {
      found <- with_db(function(con) {
        run <- latest_model_run(con)
        if (is.null(run)) return(NULL)
        list(run = run, released = released_species_db(con, run$run_id))
      })
      if (is.null(found)) {
        stop("No fitted model is available yet. The weekly fit has not run, ",
             "or the warehouse is unreachable.")
      }
      key <- paste(found$run$run_id, found$run$artifact_path)
      art <- cached_artifact(key, function() {
        readRDS(safe_artifact_path(found$run$artifact_path, settings$models_dir))
      })
      list(artifact = art, run = found$run,
           released = rewicov::sim_released_species(art, found$released),
           source = "warehouse")
    } else if (nzchar(settings$model_path)) {
      art <- cached_artifact(settings$model_path,
                             function() readRDS(settings$model_path))
      list(artifact = art,
           run = list(run_id = NA_character_, fitted_at = art$fitted_at,
                      artifact_path = settings$model_path),
           released = rewicov::sim_released_species(art),
           source = "file")
    } else {
      stop("No warehouse is configured (REWI_WH_APP_URL) and no model file ",
           "was given (REWI_SIM_MODEL_PATH).")
    }
  }, error = function(e) list(error = conditionMessage(e)))
  result
}

# ---------------------------------------------------------------------------
# Landscape archetypes
# ---------------------------------------------------------------------------

#' Precomputed landscape archetypes, one wide row each
#'
#' Archetypes are rows of covariates.site_covariate with a non-null
#' `archetype` label, written by the r-batch covariate job.
#'
#' @return data.frame(archetype, <covariates>...) or NULL
load_archetypes <- function(settings = sim_settings()) {
  if (db_configured()) {
    long <- with_db(function(con) {
      DBI::dbGetQuery(con, "
        SELECT archetype, covariate, value
          FROM covariates.site_covariate
         WHERE archetype IS NOT NULL
         ORDER BY archetype, covariate")
    })
    if (is.null(long) || nrow(long) == 0) return(NULL)
    return(rewicov::site_covariates_wide(long, id_col = "archetype"))
  }
  path <- settings$archetypes_path
  if (!nzchar(path) || !file.exists(path)) return(NULL)
  wide <- if (grepl("\\.rds$", path)) readRDS(path) else
    utils::read.csv(path, stringsAsFactors = FALSE)
  if (!"archetype" %in% names(wide)) return(NULL)
  as.data.frame(wide)
}

# ---------------------------------------------------------------------------
# Regions (X)
# ---------------------------------------------------------------------------

# Candidate column names per boundary table, tried in order. The warehouse
# loads these tables from published boundary files whose attribute names
# differ by source and vintage, so the app looks the columns up instead of
# hard-coding one spelling.
REGION_LAYERS <- list(
  state = list(label = "State", table = "us_state",
               code = c("state_fips", "statefp", "geoid", "fips"),
               name = c("name", "state_name", "stusps")),
  bcr = list(label = "Bird Conservation Region", table = "bcr",
             code = c("bcr", "bcr_code", "bcr_label", "code", "bcr_id"),
             name = c("bcr_name", "name", "bcr_label_name", "label")),
  ecoregion = list(label = "EPA Level III ecoregion", table = "ecoregion_l3",
                   code = c("eco_l3", "na_l3code", "us_l3code", "l3_code",
                            "code"),
                   name = c("na_l3name", "us_l3name", "l3_name", "name"))
)

#' Resolve the code, name and geometry columns of a boundary table
region_columns <- function(con, layer) {
  cols <- DBI::dbGetQuery(con, "
    SELECT column_name FROM information_schema.columns
     WHERE table_schema = 'core' AND table_name = $1",
    params = list(layer$table))$column_name
  geom <- DBI::dbGetQuery(con, "
    SELECT f_geometry_column AS col, srid FROM geometry_columns
     WHERE f_table_schema = 'core' AND f_table_name = $1
     ORDER BY (srid = 4326) DESC, (srid = 5070) DESC", params = list(layer$table))
  code <- intersect(layer$code, cols)
  name <- intersect(layer$name, cols)
  if (length(code) == 0 || nrow(geom) == 0) return(NULL)
  list(code = code[1], name = if (length(name)) name[1] else code[1],
       geom = geom$col[1])
}

#' Region choices for a layer: named character vector code -> "name (code)"
region_choices <- function(kind) {
  layer <- REGION_LAYERS[[kind]]
  if (is.null(layer)) return(NULL)
  with_db(function(con) {
    cc <- region_columns(con, layer)
    if (is.null(cc)) return(NULL)
    sql <- sprintf("SELECT DISTINCT %s::text AS code, %s::text AS name FROM core.%s ORDER BY 2",
                   DBI::dbQuoteIdentifier(con, cc$code),
                   DBI::dbQuoteIdentifier(con, cc$name),
                   DBI::dbQuoteIdentifier(con, layer$table))
    rows <- DBI::dbGetQuery(con, sql)
    rows <- rows[!is.na(rows$code), , drop = FALSE]
    stats::setNames(rows$code, ifelse(rows$name == rows$code, rows$code,
                                      paste0(rows$name, " (", rows$code, ")")))
  })
}

#' Outline (simplified GeoJSON, EPSG:4326) and an interior point of a region
region_outline <- function(kind, code) {
  layer <- REGION_LAYERS[[kind]]
  if (is.null(layer) || is.null(code) || !nzchar(code)) return(NULL)
  with_db(function(con) {
    cc <- region_columns(con, layer)
    if (is.null(cc)) return(NULL)
    g <- DBI::dbQuoteIdentifier(con, cc$geom)
    sql <- sprintf("
      WITH r AS (SELECT ST_Transform(ST_Union(%s), 4326) AS g
                   FROM core.%s WHERE %s::text = $1)
      SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(g, 0.01)) AS geojson,
             ST_X(ST_PointOnSurface(g)) AS lon, ST_Y(ST_PointOnSurface(g)) AS lat,
             ST_XMin(g) AS xmin, ST_YMin(g) AS ymin, ST_XMax(g) AS xmax,
             ST_YMax(g) AS ymax
        FROM r WHERE g IS NOT NULL",
      g, DBI::dbQuoteIdentifier(con, layer$table),
      DBI::dbQuoteIdentifier(con, cc$code))
    out <- DBI::dbGetQuery(con, sql, params = list(as.character(code)))
    if (nrow(out) == 0) NULL else as.list(out[1, ])
  })
}
