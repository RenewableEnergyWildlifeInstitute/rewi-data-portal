# syntax=docker/dockerfile:1
#
# rewi/solar-camtrap-sim -- the R25 solar facility camera-trap simulator
# (architecture.md 10.6), served at /apps/solar-camtrap-sim/ for logged-in
# users (apps/registry.yaml, audience logged_in, db_role wh_app).
#
# rewicov's source comes from the named build context "rewicov"
# (apps/spatcovext), so this directory stays the build context:
#
#   docker build -t rewi/r-geo:4.3.3 apps/r-geo
#   docker build --build-context rewicov=apps/spatcovext -t rewi/solar-camtrap-sim apps/solar-camtrap-sim
#   docker build --build-context rewicov=apps/spatcovext --target test apps/solar-camtrap-sim
#
# compose: build.additional_contexts: { rewicov: ../apps/spatcovext }.
# Stages: deps (renv.lock, identical to apps/spatcovext/renv.lock) -> pkg
# (rewicov installed) -> test (app tests incl. shinytest2) | runtime.

FROM rewi/r-geo:4.3.3 AS deps
COPY renv.lock /tmp/renv.lock
RUN Rscript -e 'renv::restore(lockfile = "/tmp/renv.lock", library = .libPaths()[1], prompt = FALSE)' \
 && Rscript -e 'for (p in c("sf", "terra", "shiny", "bslib", "leaflet", "leaflet.extras", "callr", "ggplot2", "RPostgres")) library(p, character.only = TRUE)' \
 && rm -rf /opt/renv/cache/* /tmp/renv.lock

FROM deps AS pkg
WORKDIR /build
COPY --from=rewicov . rewicov/
RUN R CMD build --no-build-vignettes --no-manual rewicov \
 && R CMD INSTALL --library="$(Rscript -e 'cat(.libPaths()[1])')" rewicov_*.tar.gz

# App tests with a fixture model (no warehouse). The browser test needs
# Chrome: Chrome for Testing's headless shell, fetched by chromote, plus the
# shared libraries it loads. None of this reaches the runtime image.
FROM pkg AS test
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libnss3 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
        libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 libasound2 \
        libpango-1.0-0 libcairo2 unzip \
 && rm -rf /var/lib/apt/lists/*
USER rewi
ENV HOME=/home/rewi
RUN Rscript -e 'p <- chromote::chrome_versions_add("latest-stable", "chrome-headless-shell"); cat(p, file = "/home/rewi/.chrome-path")'
COPY --chown=rewi:rewi . /app
WORKDIR /app
ENV REWI_REQUIRE_BROWSER_TEST=true \
    REWI_CHROME_NO_SANDBOX=true
RUN CHROMOTE_CHROME="$(cat /home/rewi/.chrome-path)" Rscript tests/testthat.R

FROM deps AS runtime
COPY --from=pkg /usr/local/lib/R/site-library/rewicov /usr/local/lib/R/site-library/rewicov
COPY --chown=rewi:rewi app.R /app/app.R
COPY --chown=rewi:rewi R /app/R
ENV REWICOV_CACHE_DIR=/cache \
    REWI_MODELS_DIR=/models

USER rewi
WORKDIR /app
EXPOSE 3838

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:3838/healthz || exit 1

# Plain shiny::runApp, NOT Shiny Server OSS: Shiny Server does not pass request
# headers through to session$request (architecture.md section 3).
CMD ["R", "--no-echo", "-e", "shiny::runApp('/app', host = '0.0.0.0', port = 3838, launch.browser = FALSE)"]
