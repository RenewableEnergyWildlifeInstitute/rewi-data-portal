# ---------------------------------------------------------------------------
# Warehouse connections for the R apps and r-batch jobs
# ---------------------------------------------------------------------------
#
# Each R process connects as exactly one Warehouse role, named by a URL in the
# environment (REWI_WH_APP_URL for the apps, REWI_WH_TRAINER_URL for r-batch;
# deploy/compose.yaml sets both). The URL is parsed here rather than handed to
# libpq as a connection string, so a password containing URL-escaped
# characters works and a malformed URL fails with a clear message instead of
# silently falling back to libpq defaults.

#' Parse a postgresql:// URL into DBI::dbConnect() arguments
#'
#' @param url character `postgresql://user:password@host:port/dbname?k=v`
#' @return named list (host, port, user, password, dbname, plus any query
#'   parameters such as sslmode)
#' @export
rewi_parse_pg_url <- function(url) {
  if (!is.character(url) || length(url) != 1 || !nzchar(url)) {
    stop("rewi_parse_pg_url: empty database URL")
  }
  re <- "^postgres(ql)?://(([^:@/]*)(:([^@/]*))?@)?([^:/?]*)(:([0-9]+))?(/([^?]*))?(\\?(.*))?$"
  m <- regmatches(url, regexec(re, url))[[1]]
  if (length(m) == 0) {
    stop("rewi_parse_pg_url: not a postgresql:// URL")
  }
  dec <- function(x) if (nzchar(x)) utils::URLdecode(x) else NULL
  args <- list(host = dec(m[7]), port = if (nzchar(m[9])) as.integer(m[9]) else NULL,
               user = dec(m[4]), password = dec(m[6]), dbname = dec(m[11]))
  if (nzchar(m[13])) {
    for (kv in strsplit(m[13], "&", fixed = TRUE)[[1]]) {
      p <- strsplit(kv, "=", fixed = TRUE)[[1]]
      if (length(p) == 2 && nzchar(p[1])) args[[p[1]]] <- utils::URLdecode(p[2])
    }
  }
  Filter(Negate(is.null), args)
}

#' Connect to the Warehouse as the role named by an environment variable
#'
#' When the variable is unset, libpq's own `PG*` variables are used (compose
#' sets those too), so a developer can point at a tunnel with PGHOST etc.
#'
#' @param env_var name of the environment variable holding the URL
#' @param application_name shown in pg_stat_activity
#' @param ... further [DBI::dbConnect()] arguments, e.g. `bigint = "character"`
#'   (the batch jobs use it so bigint keys never pass through doubles, where
#'   paste0() would print 100000 as "1e+05")
#' @return a DBI connection
#' @export
rewi_db_connect <- function(env_var = "REWI_WH_APP_URL",
                            application_name = "rewicov", ...) {
  for (pkg in c("DBI", "RPostgres")) {
    if (!requireNamespace(pkg, quietly = TRUE)) {
      stop("rewi_db_connect needs the ", pkg, " package")
    }
  }
  url <- Sys.getenv(env_var, "")
  args <- if (nzchar(url)) rewi_parse_pg_url(url) else list()
  args$application_name <- application_name
  do.call(DBI::dbConnect, c(list(RPostgres::Postgres()), args, list(...)))
}
