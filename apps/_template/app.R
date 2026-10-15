# REWI app template -- a minimal Shiny app that follows the portal app contract.
#
# Copy this directory to apps/<your-slug>/, add an entry to apps/registry.yaml,
# run `python3 apps/tools/gen_caddy.py`, and see README.md for the details.
#
# The contract (architecture.md section 10.4):
#   * served under /apps/<slug>/ -- Caddy strips that prefix, so the app itself
#     serves from "/" and must use *relative* URLs for its own assets;
#   * trust only the X-Rewi-* headers: Caddy deletes any the browser sent and
#     re-adds them from CKAN's /rewi/app-auth/<slug> answer;
#   * answer GET /healthz with 200 without needing a session (monitoring and
#     the container healthcheck hit it; Caddy lets it through unauthenticated);
#   * read the Warehouse only as wh_app (aggregates, sim.*, covariates.*) or
#     through the public CKAN API -- never fact tables;
#   * link /rewi/tokens.css so the app looks like the portal.

library(shiny)

# Identity headers, as Shiny exposes them on session$request (Rook style:
# upper-cased, dashes to underscores, HTTP_ prefix). Empty string when the
# app's audience is public and nobody is logged in.
rewi_user <- function(session) {
  req <- session$request
  value <- function(name) {
    v <- req[[name]]
    if (is.null(v)) "" else as.character(v)
  }
  list(
    id = value("HTTP_X_REWI_USER_ID"),
    name = value("HTTP_X_REWI_USER_NAME"),
    sysadmin = identical(tolower(value("HTTP_X_REWI_SYSADMIN")), "true")
  )
}

# A plain-text health endpoint. Shiny has no router, but when `ui` is a
# function its return value may be an httpResponse, and `uiPattern` below lets
# /healthz reach it. Keep it cheap: no database, no network.
healthz_response <- function() {
  httpResponse(
    status = 200L,
    content_type = "text/plain; charset=utf-8",
    content = "ok\n",
    headers = list("Cache-Control" = "no-store")
  )
}

page_ui <- fluidPage(
  tags$head(
    # Absolute: tokens.css is served by CKAN (rewi_theme), not by this app.
    tags$link(rel = "stylesheet", href = "/rewi/tokens.css"),
    tags$title("REWI app template")
  ),
  tags$main(
    class = "container",
    h1("REWI app template"),
    p("This app is running behind the portal proxy."),
    uiOutput("whoami")
  )
)

ui <- function(req) {
  if (identical(req$PATH_INFO, "/healthz")) {
    return(healthz_response())
  }
  page_ui
}

server <- function(input, output, session) {
  user <- rewi_user(session)

  output$whoami <- renderUI({
    if (!nzchar(user$id)) {
      return(p("You are not logged in."))
    }
    tagList(
      p("Logged in as ", strong(user$name), "."),
      if (user$sysadmin) p("You are a portal sysadmin.")
    )
  })
}

# The whole path must match uiPattern (Shiny anchors it), so this admits
# exactly "/" and "/healthz"; static assets still go to Shiny's own handlers.
shinyApp(ui = ui, server = server, uiPattern = "(/|/healthz)")
