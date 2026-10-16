# syntax=docker/dockerfile:1
#
# rewi/r-batch -- the r-batch job image (architecture.md sections 3 and 10.6):
# rewi/r-geo:4.3.3 plus the rewicov package, glmmTMB and RPostgres, with the
# jobs in /srv/jobs. Run by host systemd timers as
#
#   docker compose --profile batch run --rm r-batch Rscript jobs/covariates_refresh.R
#   docker compose --profile batch run --rm r-batch Rscript jobs/fit_sim_model.R
#
# rewicov's source comes from the named build context "rewicov"
# (apps/spatcovext), so this directory stays the build context:
#
#   docker build -t rewi/r-geo:4.3.3 apps/r-geo
#   docker build --build-context rewicov=apps/spatcovext -t rewi/r-batch apps/jobs
#
# compose: build.additional_contexts: { rewicov: ../apps/spatcovext }.
# renv.lock is the same lockfile as apps/spatcovext/renv.lock (copied, so each
# image restores exactly what rewicov was tested with).

FROM rewi/r-geo:4.3.3 AS deps
COPY renv.lock /tmp/renv.lock
RUN Rscript -e 'renv::restore(lockfile = "/tmp/renv.lock", library = .libPaths()[1], prompt = FALSE)' \
 && Rscript -e 'for (p in c("sf", "terra", "glmmTMB", "RPostgres")) library(p, character.only = TRUE)' \
 && rm -rf /opt/renv/cache/* /tmp/renv.lock

FROM deps AS pkg
WORKDIR /build
COPY --from=rewicov . rewicov/
RUN R CMD build --no-build-vignettes --no-manual rewicov \
 && R CMD INSTALL --library="$(Rscript -e 'cat(.libPaths()[1])')" rewicov_*.tar.gz

FROM deps AS runtime
COPY --from=pkg /usr/local/lib/R/site-library/rewicov /usr/local/lib/R/site-library/rewicov
COPY --chown=rewi:rewi _runner.R covariates_refresh.R fit_sim_model.R archetypes.csv /srv/jobs/
# The scripts must parse and their option parser must reject typos before
# the image is accepted.
RUN Rscript -e 'for (f in list.files("/srv/jobs", "\\.R$", full.names = TRUE)) parse(f)' \
 && Rscript -e 'source("/srv/jobs/_runner.R"); stopifnot(identical(job_args(list(dry_run = FALSE), "--dry-run")$dry_run, TRUE)); stopifnot(inherits(try(job_args(list(dry_run = FALSE), "--dryrun"), silent = TRUE), "try-error"))' \
 && Rscript -e 'library(rewicov); stopifnot(is.function(job_fit_sim_model), is.function(job_covariates_refresh)); rewicov::sim_archetype_sites("/srv/jobs/archetypes.csv")'

ENV REWICOV_CACHE_DIR=/cache \
    REWI_MODELS_DIR=/models
RUN mkdir -p /models && chown rewi:rewi /models
USER rewi
WORKDIR /srv
ENTRYPOINT ["Rscript"]
CMD ["-e", "cat('usage: Rscript jobs/covariates_refresh.R | jobs/fit_sim_model.R\\n')"]
