library(shiny)
library(leaflet)
library(rewicov)

# The page is themed from the REWI design tokens: rewi_bs_theme() (bslib,
# Bootstrap 5) plus /rewi/tokens.css, which CKAN serves on the same origin and
# which also declares the Barlow font faces. The pre-portal palette (#005f73,
# #ee9b00, #0a9396) is gone; slate #425563 is kept as the secondary colour.
#
#   navy text    #32394e  headings, labels, table headers, download button
#   orange       #dd7527  primary button and progress fills (large bold text)
#   orange text  #a95510  links and small text accents (AA on white)
#   slate        #425563  body copy, secondary accents
#   off-white    #f7f8f8  panel summaries
ui_page <- fluidPage(
  theme = rewi_bs_theme(),

  tags$head(
    tags$link(rel = "stylesheet", href = "/rewi/tokens.css"),
    tags$style(HTML("
    /* ---- Base ---- */
    body {
      font-family: var(--rewi-font, 'Barlow', 'Helvetica Neue', Arial, sans-serif);
      color: var(--rewi-slate-alt, #425563);
      background-color: var(--rewi-off-white, #f7f8f8);
    }

    /* ---- Title bar ---- */
    .container-fluid > h2:first-of-type,
    .title-panel, h1, h2 {
      color: var(--rewi-navy-text, #32394e);
      font-weight: 700;
    }

    /* ---- Sidebar ---- */
    .well {
      background-color: #ffffff;
      border: 1px solid var(--rewi-divider, #d6dbde);
      border-radius: 0;
      box-shadow: var(--rewi-shadow-card, 0 2px 7px 3px rgba(92,111,124,.15));
    }

    /* ---- Labels & text ---- */
    label, .control-label {
      color: var(--rewi-navy-text, #32394e);
      font-weight: 700;
    }

    /* ---- Primary action button (Run Extraction): large bold label so white
       on orange meets the large-text contrast ratio ---- */
    .btn-rewi-primary {
      background-color: var(--rewi-orange, #dd7527);
      border-color: var(--rewi-orange, #dd7527);
      color: #ffffff;
      font-weight: 700;
      font-size: 1.16625rem;
      border-radius: 0;
      width: 100%;
      padding: 8px 16px;
    }
    .btn-rewi-primary:hover, .btn-rewi-primary:focus {
      background-color: var(--rewi-orange-text, #a95510);
      border-color: var(--rewi-orange-text, #a95510);
      color: #ffffff;
    }

    /* ---- Download button ---- */
    .btn-rewi-download {
      background-color: var(--rewi-navy-text, #32394e);
      border-color: var(--rewi-navy-text, #32394e);
      color: #ffffff;
      font-weight: 700;
      border-radius: 0;
      width: 100%;
      padding: 8px 16px;
    }
    .btn-rewi-download:hover, .btn-rewi-download:focus {
      background-color: var(--rewi-slate-alt, #425563);
      border-color: var(--rewi-slate-alt, #425563);
      color: #ffffff;
    }

    /* ---- Collapsible panels ---- */
    details.panel { margin-bottom: 8px; }
    details.panel > summary {
      cursor: pointer;
      font-weight: 700;
      padding: 7px 10px;
      background: var(--rewi-off-white, #f7f8f8);
      border: 1px solid var(--rewi-divider, #d6dbde);
      border-radius: 0;
      list-style: none;
      user-select: none;
      color: var(--rewi-navy-text, #32394e);
      font-size: 13px;
    }
    details.panel > summary:hover {
      background: var(--rewi-panel-light, #e7eaeb);
    }
    details.panel > summary::-webkit-details-marker { display: none; }
    details.panel > summary::before {
      content: '\\25B6  ';
      font-size: 9px;
      margin-right: 5px;
      color: var(--rewi-slate-alt, #425563);
    }
    details.panel[open] > summary::before { content: '\\25BC  '; }
    details.panel[open] > summary {
      margin-bottom: 0;
      background: var(--rewi-panel-light, #e7eaeb);
    }
    details.panel > .panel-body {
      border: 1px solid var(--rewi-divider, #d6dbde);
      border-top: none;
      border-radius: 0;
      padding: 8px 10px;
      background: #ffffff;
    }

    /* ---- Checkboxes ---- */
    .checkbox label, .radio label, .form-check-label {
      color: var(--rewi-slate-alt, #425563);
      font-weight: 300;
    }

    /* ---- Select inputs ---- */
    .selectize-input, .form-control {
      border-color: var(--rewi-border, #adb7bd);
      border-radius: 0;
    }
    .selectize-input.focus, .form-control:focus {
      border-color: var(--rewi-focus, #1565c0);
      box-shadow: 0 0 0 2px rgba(21,101,192,0.2);
    }

    /* ---- Status table ---- */
    .table { color: var(--rewi-slate-alt, #425563); }
    .table > thead > tr > th {
      background-color: var(--rewi-navy-text, #32394e);
      color: #ffffff;
      border-color: var(--rewi-navy-text, #32394e);
    }

    /* ---- Console log ---- */
    #consoleLog {
      max-height: 300px;
      overflow-y: auto;
      font-size: 12px;
      margin: 0;
      background: var(--rewi-off-white, #f7f8f8);
      border-color: var(--rewi-divider, #d6dbde);
      color: var(--rewi-slate-alt, #425563);
    }

    /* ---- Links: darker orange for AA contrast at body sizes ---- */
    a { color: var(--rewi-orange-text, #a95510); }
    a:hover { color: var(--rewi-navy-text, #32394e); }

    /* ---- Text-style action links (load example data) ---- */
    .btn-rewi-link {
      background: none; border: none; padding: 0 0 6px 0;
      color: var(--rewi-orange-text, #a95510); font-size: 12px;
      text-decoration: underline; cursor: pointer; display: block;
    }

    /* ---- Progress bar ---- */
    .progress-bar {
      background-color: var(--rewi-orange, #dd7527);
    }

    /* ---- Map container ---- */
    .leaflet-container {
      border: 1px solid var(--rewi-divider, #d6dbde);
      border-radius: 0;
    }

    /* ---- Horizontal rules ---- */
    hr {
      border-color: var(--rewi-divider, #d6dbde);
    }
  "))),

  titlePanel("Spatial Covariate Extractor"),

  sidebarLayout(
    sidebarPanel(
      fileInput("files", "Upload Spatial Files (KMZ, KML, SHP, GeoJSON)",
                multiple = TRUE,
                accept = c(".kmz", ".kml", ".zip", ".geojson", ".shp", ".dbf", ".prj", ".shx")),

      actionButton("load_example", "Load example data (test_poly.kml)",
                   class = "btn-rewi-link"),

      actionButton("load_example_pts", "Load example points (test_pts.geojson)",
                   class = "btn-rewi-link"),

      radioButtons("feature_type", "Feature Type:",
                   choices = c("Individual turbines / sites" = "individual",
                               "Facility-wide (union all features)" = "facility"),
                   selected = "individual"),

      hr(),

      # Fix-invalid-polygons button — hidden until invalid features detected
      uiOutput("fixInvalidUI"),

      # Download button — hidden until results are available
      uiOutput("downloadUI"),

      # --- Buffer scales (collapsible, open by default) ---
      tags$details(class = "panel", open = NA,
        tags$summary("Buffer Scales (meters)"),
        tags$div(class = "panel-body",
          checkboxGroupInput("buffers", NULL,
                             choices = c("0 (polygon only)" = 0,
                                         400, 500, 750, 1000, 1600,
                                         2000, 3000, 5000, 10000, 12000),
                             selected = c(400, 1600, 3000, 12000))
        )
      ),

      # --- Variables (collapsible, open by default) ---
      tags$details(class = "panel", open = NA,
        tags$summary("Variables"),
        tags$div(class = "panel-body",
          checkboxGroupInput("variables", NULL,
                             choices = c("Elevation (3DEP/CDEM)" = "elevation",
                                         "Land Cover (NLCD/CCRS)" = "landcover",
                                         "Hydrography (NHDPlus HR)" = "hydro",
                                         "Structures (USGS/CanVec)" = "structures",
                                         "Transportation (USGS TNM)" = "transportation"),
                             selected = "elevation")
        )
      ),

      # --- Facility predictors (CSV-defined; see predictor_definitions.csv) ---
      tags$details(class = "panel", open = NA,
        tags$summary("Facility Predictors"),
        tags$div(class = "panel-body",
          checkboxGroupInput("predictors", NULL,
                             choices = c(
                               "Regions (BCR, ecoregions)"            = "regions",
                               "Climate (CHELSA monthly)"             = "climate",
                               "Hydrography areas (NHD lakes/ponds/wetlands)" = "hydro_area",
                               "CEC NALCMS 2020 land cover"           = "cec",
                               "Proximity flags (coast, Great Lakes)" = "proximity",
                               "DEM metrics (elevation, ruggedness, area)" = "dem"
                             ),
                             selected = NULL)
        )
      ),

      # --- Climate options (shown when Climate predictor is selected) ---
      conditionalPanel(
        condition = "input.predictors && input.predictors.indexOf('climate') > -1",
        tags$details(class = "panel", open = NA,
          tags$summary("Climate (CHELSA v2.1)"),
          tags$div(class = "panel-body",
            tags$p("1981–2010 monthly normals. Units: precipitation mm/month,
                    temperature °C, wind m/s (values are already scaled).",
                   style = "font-size: 11px; color: #5c6f7c; margin-top: 0;"),
            checkboxGroupInput("climate_vars", "Variables:",
                               choices = c("Precipitation (pr)" = "pr",
                                           "Temperature (t)"    = "t",
                                           "Wind speed (w)"     = "w"),
                               selected = c("pr", "t", "w")),
            checkboxGroupInput("climate_months", "Months:",
                               choices = setNames(as.character(1:12), month.abb),
                               selected = as.character(1:12), inline = TRUE)
          )
        )
      ),

      # --- CEC NALCMS 2020 info (shown when CEC predictor is selected) ---
      conditionalPanel(
        condition = "input.predictors && input.predictors.indexOf('cec') > -1",
        tags$details(class = "panel", open = NA,
          tags$summary("CEC NALCMS 2020"),
          tags$div(class = "panel-body",
            tags$p("North American Land Cover 2020, 30 m (19 classes). Emits per-buffer
                    class areas V1–V19 + aggregates (forest, shrub, grass, …) in
                    hectares, plus a dominant-cover label. Distinct from the NLCD option.",
                   style = "font-size: 11px; color: #5c6f7c; margin-top: 0;"),
            tags$p("Reads a local Cloud-Optimized GeoTIFF (CONUS, 30 m) for fast
                    offline windowed extraction. Alaska / outside-CONUS AOIs fall back
                    to online sources or return NA.",
                   style = "font-size: 11px; color: #5c6f7c; margin-top: 4px;")
          )
        )
      ),

      # --- Landscape metrics (collapsible, closed by default) ---
      conditionalPanel(
        condition = "input.variables.indexOf('landcover') > -1", #Reference current state of the landscape selection to see if "landcover" is selected
        tags$details(class = "panel",
          tags$summary("Landscape Metrics"),
          tags$div(class = "panel-body",
            tags$p("Landscape-level metrics produce one value per buffer;
                    class-level metrics produce one per land-cover class.",
                   style = "font-size: 11px; color: #5c6f7c; margin-top: 0;"),

            # --- NLCD Year Comparison ---
            tags$strong("NLCD Year Comparison", style = "font-size: 12px; color: #32394e;"),
            numericInput("reference_year", "Reference Year:",
                         value = 2010, min = 2001, max = 2021, step = 1),
            checkboxGroupInput("nlcd_direction", "Compare:",
                               choices = c("Pre (closest NLCD year before)" = "pre",
                                           "Post (closest NLCD year after)" = "post"),
                               selected = c("pre", "post")),
            uiOutput("nlcd_year_feedback"),
            tags$hr(style = "margin: 6px 0;"),

            tags$strong("Landscape-level", style = "font-size: 12px; color: #32394e;"),
            checkboxGroupInput("lsm_metrics_landscape", NULL,
                               choices = c(
                                 "Shannon Diversity (SHDI)"              = "lsm_l_shdi",
                                 "Simpson Diversity (SIDI)"              = "lsm_l_sidi",
                                 "Shannon Evenness (SHEI)"               = "lsm_l_shei",
                                 "Simpson Evenness (SIEI)"               = "lsm_l_siei",
                                 "Patch Richness (PR)"                   = "lsm_l_pr",
                                 "Number of Patches (NP)"                = "lsm_l_np",
                                 "Patch Density (PD)"                    = "lsm_l_pd",
                                 "Edge Density (ED)"                     = "lsm_l_ed",
                                 "Landscape Shape Index (LSI)"           = "lsm_l_lsi",
                                 "Contagion (CONTAG)"                    = "lsm_l_contag",
                                 "Patch Cohesion (COHESION)"             = "lsm_l_cohesion",
                                 "Aggregation Index (AI)"                = "lsm_l_ai",
                                 "Mean Patch Area (AREA_MN)"             = "lsm_l_area_mn",
                                 "Patch Area CV (AREA_CV)"               = "lsm_l_area_cv",
                                 "Interspersion & Juxtaposition (IJI)"   = "lsm_l_iji"
                               ),
                               selected = c("lsm_l_shdi", "lsm_l_pr")),
            tags$strong("Class-level", style = "font-size: 12px; color: #32394e;"),
            checkboxGroupInput("lsm_metrics_class", NULL,
                               choices = c(
                                 "% of Landscape (PLAND)"       = "lsm_c_pland",
                                 "Class Area (CA)"              = "lsm_c_ca",
                                 "Patches (NP)"                 = "lsm_c_np",
                                 "Patch Density (PD)"           = "lsm_c_pd",
                                 "Edge Density (ED)"            = "lsm_c_ed",
                                 "Largest Patch Index (LPI)"    = "lsm_c_lpi",
                                 "Aggregation Index (AI)"       = "lsm_c_ai",
                                 "Clumpiness (CLUMPY)"          = "lsm_c_clumpy",
                                 "Patch Cohesion (COHESION)"    = "lsm_c_cohesion"
                               ),
                               selected = "lsm_c_pland")
          )
        )
      ),

      # --- Terrain / landform metrics (shown when Elevation is selected) ---
      conditionalPanel(
        condition = "input.variables.indexOf('elevation') > -1",
        tags$details(class = "panel",
          tags$summary("Terrain / Landform Metrics"),
          tags$div(class = "panel-body",
            tags$p("Summaries derived from the elevation surface (EPSG:5070),
                    computed as the mean within each buffer.",
                   style = "font-size: 11px; color: #5c6f7c; margin-top: 0;"),
            checkboxGroupInput("terrain_metrics", NULL,
                               choices = c(
                                 "Mean elevation"        = "elev_mean",
                                 "Mean slope (degrees)"  = "slope_mean",
                                 "Topographic roughness" = "roughness_mean"
                               ),
                               selected = c("elev_mean", "slope_mean", "roughness_mean"))
          )
        )
      ),

      selectInput("resolution", "Download Resolution (m/px):",
                  choices = c("10 m (recommended)" = 10,
                              "30 m (faster)" = 30,
                              "1 m (very slow, small AOIs only)" = 1),
                  selected = 10),

      actionButton("process", "Run Extraction", class = "btn-rewi-primary")
    ),

    mainPanel(
      leafletOutput("map", height = "550px"),
      br(),
      tableOutput("statusTable"),
      br(),
      tags$details(class = "panel", open = NA,
        tags$summary("Console Log"),
        tags$div(class = "panel-body",
          verbatimTextOutput("consoleLog")
        )
      )
    )
  )
)

# GET /healthz answers without building the page (see app.R's uiPattern).
ui <- function(req) {
  if (identical(req$PATH_INFO, "/healthz")) return(healthz_response())
  ui_page
}
