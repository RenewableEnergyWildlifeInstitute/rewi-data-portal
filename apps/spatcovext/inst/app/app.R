# Spatial covariate extractor (the original spatCovExt app), served by the
# rewicov package. Run with plain shiny::runApp() -- not Shiny Server OSS,
# which does not pass the portal's X-Rewi-* headers through -- e.g.
#
#   shiny::runApp(system.file("app", package = "rewicov"), port = 3838)
#
# The pipeline comes from library(rewicov) (loaded in ui.R / server.R).
library(shiny)

source("ui.R", local = TRUE)
source("server.R", local = TRUE)

# The whole request path must match uiPattern (Shiny anchors it), so this
# admits exactly "/" and "/healthz"; static assets still go to Shiny's own
# handlers. ui() returns healthz_response() for /healthz.
shinyApp(ui = ui, server = server, uiPattern = "(/|/healthz)")
