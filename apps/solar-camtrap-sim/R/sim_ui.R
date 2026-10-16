# User interface: Simulate (X, Y, Z inputs and results), Model card, About.

sim_y_inputs <- function() {
  v <- rewicov::sim_vocabulary()
  label_of <- function(x) stats::setNames(x, tools::toTitleCase(gsub("_", " ", x)))
  shiny::tagList(
    shiny::numericInput("capacity_mw", "Capacity (MW)", value = 20, min = 0.1, step = 1),
    shiny::numericInput("footprint_ha", "Footprint (ha)", value = 40, min = 0.5, step = 1),
    shiny::selectInput("panel_mount", "Panel mount", label_of(v$panel_mount),
                       selected = "single_axis_tracker"),
    shiny::numericInput("panel_height_min_m", "Minimum panel height (m)",
                        value = 1, min = 0, max = 5, step = 0.1),
    shiny::numericInput("row_spacing_m", "Row spacing (m)", value = 6, min = 1,
                        max = 30, step = 0.5),
    shiny::selectInput("fence_type", "Fence type", label_of(v$fence_type),
                       selected = "chain_link"),
    shiny::checkboxInput("wildlife_permeable_fence", "Wildlife-permeable fence",
                         value = FALSE),
    shiny::selectInput("vegetation_cover", "Vegetation cover",
                       label_of(v$vegetation_cover), selected = "turf_grass"),
    shiny::selectInput("vegetation_mgmt", "Vegetation management",
                       label_of(v$vegetation_mgmt), selected = "mow"),
    shiny::selectInput("lighting", "Lighting", label_of(v$lighting),
                       selected = "none"))
}

sim_sidebar <- function() {
  bslib::sidebar(
    width = 340,
    bslib::accordion(
      open = c("Region (X)", "Landscape (Z)"),
      bslib::accordion_panel(
        "Region (X)",
        shiny::selectInput("region_kind", "Pick a region by",
                           c("State" = "state", "Bird Conservation Region" = "bcr",
                             "EPA Level III ecoregion" = "ecoregion")),
        shiny::selectizeInput("region_code", NULL, choices = NULL,
                              options = list(placeholder = "Choose a region")),
        shiny::helpText("Then click the map to place the facility, or draw its ",
                        "outline with the polygon tool. Without a click, the ",
                        "region's interior point is used.")),
      bslib::accordion_panel("Build and management (Y)", sim_y_inputs()),
      bslib::accordion_panel(
        "Landscape (Z)",
        shiny::radioButtons("z_source", NULL,
                            c("Compute for my site" = "site",
                              "Use a landscape archetype" = "archetype")),
        shiny::conditionalPanel(
          "input.z_source == 'archetype'",
          shiny::selectInput("archetype", "Archetype", choices = NULL)),
        shiny::conditionalPanel(
          "input.z_source == 'site'",
          shiny::actionButton("compute_landscape", "Compute landscape",
                              class = "btn-secondary w-100"),
          shiny::helpText("Land cover, terrain, water and climate within 400 m ",
                          "to 12 km of the footprint. A new site takes a few ",
                          "minutes; sites computed before are instant.")),
        shiny::uiOutput("landscape_status"))),
    shiny::actionButton("simulate", "Simulate", class = "btn-primary btn-lg w-100"))
}

sim_results_panel <- function() {
  shiny::tagList(
    shiny::uiOutput("model_status"),
    leaflet::leafletOutput("map", height = "420px"),
    shiny::uiOutput("extrapolation_banner"),
    bslib::navset_card_underline(
      title = "Expected detections per 100 camera-days (80% interval)",
      bslib::nav_panel("By species",
                       shiny::tableOutput("summary_table"),
                       shiny::plotOutput("summary_plot", height = "auto")),
      bslib::nav_panel("Alternative management",
                       shiny::helpText("Each column changes one choice of your ",
                                       "design; values are point estimates."),
                       shiny::tableOutput("alternatives_table")),
      bslib::nav_panel("Caveats", shiny::uiOutput("caveats"))),
    shiny::downloadButton("download_csv", "Download CSV", class = "btn-secondary"))
}

sim_page <- function() {
  bslib::page_navbar(
    title = "Solar facility camera-trap simulator",
    theme = rewicov::rewi_bs_theme(),
    header = shiny::tags$head(
      # Absolute: tokens.css is served by CKAN on the same origin.
      shiny::tags$link(rel = "stylesheet", href = "/rewi/tokens.css"),
      shiny::tags$style(shiny::HTML("
        .navbar { border-bottom: var(--rewi-accent-border, 5px) solid var(--rewi-orange, #dd7527); }
        .alert-extrapolation { border-left: 5px solid var(--rewi-orange, #dd7527); }
      "))),
    bslib::nav_panel("Simulate",
                     bslib::layout_sidebar(sidebar = sim_sidebar(), sim_results_panel())),
    bslib::nav_panel("Model card", shiny::uiOutput("model_card")),
    bslib::nav_panel(
      "About",
      shiny::tags$h2("What this answers"),
      shiny::tags$p("If a solar facility were built in region X, with building ",
                    "and management choices Y, in landscape Z, what wildlife ",
                    "would camera traps be expected to detect?"),
      shiny::uiOutput("caveats_about"),
      shiny::uiOutput("docs_link")),
    bslib::nav_spacer(),
    bslib::nav_item(shiny::textOutput("whoami", inline = TRUE)))
}

#' The Shiny ui function: /healthz short-circuits before any page is built
sim_ui <- function(req) {
  if (identical(req$PATH_INFO, "/healthz")) return(rewicov::healthz_response())
  sim_page()
}
