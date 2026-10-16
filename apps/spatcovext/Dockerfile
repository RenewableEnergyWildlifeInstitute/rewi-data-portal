# syntax=docker/dockerfile:1
#
# rewi/spatcovext -- the rewicov R package and its covariate extractor app
# (architecture.md 10.5), served at /apps/covariates/ when the compose profile
# "apps-extra" is enabled.
#
#   docker build -t rewi/r-geo:4.3.3 apps/r-geo        # base image, once
#   docker build -t rewi/spatcovext apps/spatcovext
#   docker build --target test apps/spatcovext          # run the test suite
#
# Stages: deps (renv.lock restored into the site library) -> pkg (rewicov
# built and installed) -> test | runtime. The runtime stage copies only the
# installed package, not the source tree.

FROM rewi/r-geo:4.3.3 AS deps
# Restore before copying the code so editing R/ does not invalidate the slow
# package layer. RENV_CONFIG_REPOS_OVERRIDE (from the base image) points renv
# at Posit Package Manager's jammy binaries.
COPY renv.lock /tmp/renv.lock
RUN Rscript -e 'renv::restore(lockfile = "/tmp/renv.lock", library = .libPaths()[1], prompt = FALSE)' \
 && Rscript -e 'for (p in c("sf", "terra", "shiny", "bslib", "leaflet")) library(p, character.only = TRUE)' \
 && rm -rf /opt/renv/cache/* /tmp/renv.lock

FROM deps AS pkg
WORKDIR /build
COPY . rewicov/
# R CMD build honours .Rbuildignore (data/, renv/, Dockerfile ...), so only
# the package proper is installed.
RUN R CMD build --no-build-vignettes --no-manual rewicov \
 && R CMD INSTALL --library="$(Rscript -e 'cat(.libPaths()[1])')" rewicov_*.tar.gz \
 && Rscript -e 'library(rewicov); stopifnot(is.function(site_covariates))'

# Offline test suite (network tests skip unless REWICOV_NETWORK_TESTS=true).
FROM pkg AS test
WORKDIR /build/rewicov
ENV REWICOV_CACHE_DIR=/tmp/rewicov-cache
RUN Rscript -e 'res <- as.data.frame(testthat::test_local(".", reporter = "summary", stop_on_failure = TRUE)); cat("tests:", sum(res$nb), "expectations\n")'

FROM deps AS runtime
COPY --from=pkg /usr/local/lib/R/site-library/rewicov /usr/local/lib/R/site-library/rewicov
# Example files for the app's "load example" buttons (inst/app/server.R).
COPY --chown=rewi:rewi data/example /opt/rewicov/example
ENV REWICOV_EXAMPLE_DIR=/opt/rewicov/example \
    REWICOV_CACHE_DIR=/cache

USER rewi
WORKDIR /app
EXPOSE 3838

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:3838/healthz || exit 1

# Plain shiny::runApp, NOT Shiny Server OSS: Shiny Server does not pass request
# headers through to session$request (architecture.md section 3).
CMD ["R", "--no-echo", "-e", "shiny::runApp(system.file('app', package = 'rewicov'), host = '0.0.0.0', port = 3838, launch.browser = FALSE)"]
