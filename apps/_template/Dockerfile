# syntax=docker/dockerfile:1
#
# REWI app template image. Build the base first:
#   docker build -t rewi/r-geo:4.3.3 apps/r-geo
#   docker build -t rewi/app-template apps/_template

FROM rewi/r-geo:4.3.3

# Restore the lockfile before copying the code, so editing app.R does not
# invalidate the (slow) package layer. Packages go into the site library, so
# nothing needs activating at runtime; RENV_CONFIG_REPOS_OVERRIDE (set in the
# base image) makes this pull PPM jammy binaries.
COPY renv.lock /tmp/renv.lock
RUN Rscript -e 'renv::restore(lockfile = "/tmp/renv.lock", library = .libPaths()[1], prompt = FALSE)' \
 && Rscript -e 'library(shiny)' \
 && rm -rf /opt/renv/cache/* /tmp/renv.lock

COPY --chown=rewi:rewi app.R /app/app.R

USER rewi
EXPOSE 3838

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS http://127.0.0.1:3838/healthz || exit 1

# Plain shiny::runApp, NOT Shiny Server OSS: Shiny Server does not pass request
# headers through to session$request, so the app could not see X-Rewi-User-Id.
CMD ["R", "--no-echo", "-e", "shiny::runApp('/app', host = '0.0.0.0', port = 3838)"]
