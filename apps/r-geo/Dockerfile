# syntax=docker/dockerfile:1
#
# rewi/r-geo:4.3.3 -- shared base image for every REWI R app and batch job
# (architecture.md section 3, "Base image rewi/r-geo:4.3.3").
#
# Why this image and not rocker/geospatial: rocker/geospatial is 4-5 GB and
# ships a full TeX/RStudio stack none of the apps use. This image carries only
# the system libraries that sf/terra/magick/RPostgres need to *load* (the R
# packages themselves come pre-built from Posit Package Manager), so it lands
# near 2 GB.
#
# Build:   docker build -t rewi/r-geo:4.3.3 apps/r-geo
#
# App images build FROM this one and restore their own lockfile:
#
#   FROM rewi/r-geo:4.3.3
#   COPY renv.lock /tmp/renv.lock
#   RUN Rscript -e 'renv::restore(lockfile = "/tmp/renv.lock", library = .libPaths()[1], prompt = FALSE)'
#
# Restoring into the site library (rather than a project library) means the app
# needs no renv autoloader or .Rprofile at runtime.

FROM rocker/r-ver:4.3.3

LABEL org.opencontainers.image.title="rewi/r-geo" \
      org.opencontainers.image.description="REWI shared R 4.3.3 geospatial base image (GDAL/GEOS/PROJ, renv, PPM binaries)" \
      org.opencontainers.image.vendor="REWI"

# System libraries. The -dev variants are installed (not just the runtime .so)
# so that the occasional package PPM has no jammy binary for can still compile
# from source during renv::restore(). libuv1-dev is not on the architecture's
# list but is needed: PPM's fs >= 2.0 binary (a shiny/bslib dependency) links
# against the system libuv, and cmake lets fs build from source if it must.
# curl is for container healthchecks.
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        libgdal-dev \
        libgeos-dev \
        libproj-dev \
        libudunits2-dev \
        libmagick++-dev \
        libcurl4-openssl-dev \
        libssl-dev \
        libxml2-dev \
        libfontconfig1-dev \
        libpq-dev \
        libuv1-dev \
        cmake \
        curl \
 && rm -rf /var/lib/apt/lists/*

# Every renv::restore() in an app image resolves packages from Posit Package
# Manager's pre-built Ubuntu 22.04 (jammy) binaries instead of the CRAN URL
# recorded in the lockfile, which would mean compiling sf/terra from source
# (tens of minutes per build). Exact versions still come from each app's
# renv.lock, so "latest" here does not make builds drift; PPM serves binaries
# for archived versions too.
ENV RENV_CONFIG_REPOS_OVERRIDE="https://packagemanager.posit.co/cran/__linux__/jammy/latest" \
    RENV_CONFIG_PPM_ENABLED="TRUE" \
    RENV_CONFIG_INSTALL_TRANSACTIONAL="FALSE" \
    RENV_CONFIG_AUTOLOADER_ENABLED="FALSE" \
    RENV_PATHS_CACHE="/opt/renv/cache"

# renv itself is pinned through a dated PPM snapshot so rebuilding this image
# next year installs the same renv as today. Bump RENV_SNAPSHOT deliberately.
ARG RENV_SNAPSHOT=2025-06-02
RUN Rscript -e "install.packages('renv', repos = 'https://packagemanager.posit.co/cran/__linux__/jammy/${RENV_SNAPSHOT}')" \
 && Rscript -e "library(renv); cat('renv', as.character(packageVersion('renv')), '\n')"

# Unprivileged runtime user for app images (USER rewi). /cache is created here
# and owned by that user so a named volume mounted over it (r_cache, used by
# rewicov's disk cache) inherits writable ownership on first mount.
RUN groupadd --system --gid 10001 rewi \
 && useradd --system --uid 10001 --gid rewi --home-dir /home/rewi --create-home rewi \
 && mkdir -p /cache /app /opt/renv/cache \
 && chown rewi:rewi /cache /app

ENV REWICOV_CACHE_DIR=/cache

WORKDIR /app
