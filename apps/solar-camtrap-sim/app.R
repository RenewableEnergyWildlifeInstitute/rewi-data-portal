# R25 solar facility camera-trap simulator (architecture.md 10.6), hosted at
# /apps/solar-camtrap-sim/ for logged-in users (apps/registry.yaml).
#
# "If I place a solar facility in region X with building and management Y in
# landscape Z, what wildlife would camera traps detect?"
#
# Run with plain shiny::runApp() -- not Shiny Server OSS, which does not pass
# the portal's X-Rewi-* headers to session$request:
#
#   shiny::runApp("apps/solar-camtrap-sim", port = 3838)
#
# Shiny sources R/*.R automatically before this file: sim_data.R (warehouse
# access as wh_app), sim_landscape.R (Z, cached on /cache), sim_results.R
# (predictions, tables, model card), sim_ui.R and sim_server.R.
#
# Environment (deploy/compose.yaml): REWI_WH_APP_URL, REWI_MODELS_DIR,
# REWICOV_CACHE_DIR; optional REWI_SIM_NLCD_YEAR, REWI_SIM_DOCS_URL, and for
# development without a warehouse REWI_SIM_MODEL_PATH /
# REWI_SIM_ARCHETYPES_PATH.

library(shiny)
library(rewicov)

# The whole request path must match uiPattern (Shiny anchors it): exactly "/"
# and "/healthz"; sim_ui() answers /healthz without building the page.
shinyApp(ui = sim_ui, server = sim_server, uiPattern = "(/|/healthz)")
