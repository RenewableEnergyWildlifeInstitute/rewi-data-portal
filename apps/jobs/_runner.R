# Shared command-line plumbing for the r-batch jobs (sourced, not run).
#
# The jobs are run by host systemd timers (deploy/systemd/) as
#
#   docker compose --profile batch run --rm r-batch Rscript jobs/<job>.R [--flags]
#
# Exit status: 0 = done (including "nothing to do" and "another run holds the
# lock"), 1 = failed or only partly done. The systemd unit pings
# healthchecks.io with that status, so a failed night is noticed.

#' Directory this script lives in (for files shipped next to the jobs)
job_dir <- function() {
  f <- sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE))
  if (length(f) == 0) return(getwd())
  dirname(normalizePath(f[1]))
}

#' Parse --name=value and --flag arguments into a named list
#'
#' Unknown flags are an error: a typo in a timer unit must not silently run
#' the job with defaults.
job_args <- function(defaults, args = commandArgs(TRUE)) {
  out <- defaults
  for (a in args) {
    m <- regmatches(a, regexec("^--([a-z0-9-]+)(=(.*))?$", a))[[1]]
    if (length(m) == 0) stop("unrecognised argument: ", a)
    key <- gsub("-", "_", m[2])
    if (!key %in% names(defaults)) stop("unknown option --", m[2])
    value <- if (nzchar(m[3])) m[4] else "true"
    d <- defaults[[key]]
    out[[key]] <- if (is.logical(d)) tolower(value) %in% c("true", "1", "yes") else
      if (is.numeric(d)) as.numeric(value) else value
    if (is.numeric(d) && is.na(out[[key]])) stop("--", m[2], " needs a number")
  }
  out
}

#' Integer from the environment with a default
env_int <- function(name, default) {
  v <- suppressWarnings(as.integer(Sys.getenv(name, as.character(default))))
  if (is.na(v)) default else v
}

#' Connect as wh_trainer, run `fun(con)`, disconnect, and exit
#'
#' bigint keys are read as text (see rewicov::rewi_db_connect).
run_job <- function(name, fun, ok_status = c("ok", "locked", "no_data", "dry_run")) {
  started <- Sys.time()
  rewicov::log_msg("=== ", name, " starting ===")
  con <- NULL
  status <- tryCatch({
    con <- rewicov::rewi_db_connect("REWI_WH_TRAINER_URL",
                                    application_name = paste0("r-batch ", name),
                                    bigint = "character")
    fun(con)$status
  }, error = function(e) {
    rewicov::log_msg("ERROR: ", conditionMessage(e))
    "error"
  })
  # Explicit, not on.exit(): quit() below does not unwind R frames. Closing
  # the session also releases the job's advisory lock.
  if (!is.null(con)) try(DBI::dbDisconnect(con), silent = TRUE)
  rewicov::log_msg("=== ", name, " finished: ", status, " in ",
                   round(as.numeric(difftime(Sys.time(), started, units = "mins")), 1),
                   " min ===")
  quit(save = "no", status = if (status %in% ok_status) 0L else 1L)
}
