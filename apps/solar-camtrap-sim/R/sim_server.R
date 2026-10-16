# Server: wires inputs to the pure functions in sim_data.R, sim_landscape.R
# and sim_results.R.

#' Identity headers as Caddy injects them (trusted: Caddy strips any the
#' browser sent). Empty when the request did not come through the proxy.
rewi_user <- function(session) {
  req <- session$request
  value <- function(name) {
    v <- req[[name]]
    if (is.null(v)) "" else as.character(v)
  }
  list(id = value("HTTP_X_REWI_USER_ID"), name = value("HTTP_X_REWI_USER_NAME"))
}

sim_server <- function(input, output, session) {
  settings <- sim_settings()
  rv <- shiny::reactiveValues(
    model = current_model(settings),
    archetypes = load_archetypes(settings),
    region = NULL, click = NULL, drawn = NULL, drawing = FALSE,
    landscape = NULL, landscape_label = NULL, landscape_key = NULL,
    job = NULL, job_key = NULL, result = NULL, result_base = NULL)

  user <- rewi_user(session)
  output$whoami <- shiny::renderText({
    if (nzchar(user$name)) paste("Signed in as", user$name) else ""
  })
  output$docs_link <- shiny::renderUI({
    shiny::tags$p(shiny::tags$a(href = settings$docs_url, target = "_blank",
                                "User guide for the simulator"))
  })

  # --- model --------------------------------------------------------------
  output$model_status <- shiny::renderUI({
    m <- rv$model
    if (!is.null(m$error)) {
      return(shiny::tags$div(class = "alert alert-danger", role = "alert", m$error))
    }
    if (length(m$released) == 0) {
      return(shiny::tags$div(
        class = "alert alert-info", role = "status",
        "The current model has no species that meet the release rule yet."))
    }
    NULL
  })
  output$model_card <- shiny::renderUI(model_card_ui(rv$model))

  # --- region (X) -----------------------------------------------------------
  shiny::observeEvent(input$region_kind, {
    choices <- region_choices(input$region_kind)
    shiny::updateSelectizeInput(session, "region_code",
                                choices = c("Choose a region" = "", choices %||% character(0)),
                                server = TRUE)
  })

  output$map <- leaflet::renderLeaflet({
    leaflet::leaflet() |>
      leaflet::addProviderTiles(leaflet::providers$CartoDB.Positron) |>
      leaflet::setView(lng = -96, lat = 39, zoom = 4) |>
      leaflet.extras::addDrawToolbar(
        targetGroup = "drawn",
        polylineOptions = FALSE, circleOptions = FALSE,
        circleMarkerOptions = FALSE, markerOptions = FALSE,
        rectangleOptions = leaflet.extras::drawRectangleOptions(),
        polygonOptions = leaflet.extras::drawPolygonOptions(),
        editOptions = leaflet.extras::editToolbarOptions(),
        singleFeature = TRUE)
  })

  shiny::observeEvent(input$region_code, {
    shiny::req(nzchar(input$region_code))
    outline <- region_outline(input$region_kind, input$region_code)
    rv$region <- outline
    proxy <- leaflet::leafletProxy("map") |> leaflet::clearGroup("region")
    if (!is.null(outline)) {
      proxy |>
        leaflet::addGeoJSON(outline$geojson, group = "region", weight = 2,
                            color = "#33394c", fillOpacity = 0.05) |>
        leaflet::fitBounds(outline$xmin, outline$ymin, outline$xmax, outline$ymax)
    }
  })

  # --- site -------------------------------------------------------------------
  shiny::observeEvent(input$map_draw_start, rv$drawing <- TRUE)
  shiny::observeEvent(input$map_draw_stop, rv$drawing <- FALSE)
  shiny::observeEvent(input$map_click, {
    if (isTRUE(rv$drawing) || !is.null(rv$drawn)) return()
    rv$click <- input$map_click
    leaflet::leafletProxy("map") |>
      leaflet::clearGroup("site") |>
      leaflet::addCircleMarkers(lng = input$map_click$lng, lat = input$map_click$lat,
                                group = "site", radius = 7, color = "#dd7527",
                                fillOpacity = 0.9)
  })
  shiny::observeEvent(input$map_draw_new_feature, {
    rv$drawn <- input$map_draw_new_feature
    leaflet::leafletProxy("map") |> leaflet::clearGroup("site")
  })
  shiny::observeEvent(input$map_draw_edited_features, {
    feats <- input$map_draw_edited_features$features
    if (length(feats)) rv$drawn <- feats[[1]]
  })
  shiny::observeEvent(input$map_draw_deleted_features, rv$drawn <- NULL)

  site <- shiny::reactive({
    s <- site_from_map(feature = rv$drawn, click = rv$click)
    if (is.null(s) && !is.null(rv$region)) {
      s <- site_from_map(click = list(lng = rv$region$lon, lat = rv$region$lat))
    }
    s
  })
  drawn_area <- shiny::reactive(site_polygon_area_ha(site()))
  footprint <- shiny::reactive({
    a <- drawn_area()
    if (!is.na(a)) a else input$footprint_ha
  })
  site_key <- shiny::reactive({
    s <- site()
    if (is.null(s)) return(NULL)
    rewicov::site_geometry_hash(s, footprint(), LANDSCAPE_SCALES, settings$nlcd_year)
  })

  # --- landscape (Z) --------------------------------------------------------------
  shiny::observe({
    choices <- if (is.null(rv$archetypes)) character(0) else rv$archetypes$archetype
    shiny::updateSelectInput(session, "archetype", choices = choices)
  })
  shiny::observe({
    shiny::req(input$z_source == "archetype", nzchar(input$archetype %||% ""))
    a <- rv$archetypes
    shiny::req(!is.null(a))
    rv$landscape <- a[a$archetype == input$archetype, , drop = FALSE]
    rv$landscape_label <- paste("Archetype:", input$archetype)
    rv$landscape_key <- paste0("archetype:", input$archetype)
  })
  # A computed landscape belongs to one site and footprint.
  shiny::observeEvent(site_key(), {
    if (!is.null(rv$landscape_key) && !startsWith(rv$landscape_key, "archetype:") &&
        !identical(rv$landscape_key, site_key())) {
      rv$landscape <- NULL
      rv$landscape_label <- NULL
    }
  }, ignoreNULL = FALSE)

  shiny::observeEvent(input$compute_landscape, {
    s <- site()
    if (is.null(s)) {
      shiny::showNotification("Click the map, draw a footprint or pick a region first.",
                              type = "warning")
      return()
    }
    key <- site_key()
    cached <- landscape_from_cache(s, footprint(), settings$nlcd_year)
    if (!is.null(cached)) {
      rv$landscape <- cached
      rv$landscape_label <- "Computed for your site (cached)"
      rv$landscape_key <- key
      return()
    }
    if (!is.null(rv$job) && rv$job$is_alive()) {
      if (identical(rv$job_key, key)) return()
      rv$job$kill()
    }
    rv$job <- landscape_job_start(s, footprint(), settings$nlcd_year)
    rv$job_key <- key
  })

  shiny::observe({
    job <- rv$job
    shiny::req(job)
    if (job$is_alive()) {
      shiny::invalidateLater(1500)
      return()
    }
    res <- tryCatch(job$get_result(), error = function(e) e)
    shiny::isolate({
      if (inherits(res, "error") || !is.data.frame(res) || nrow(res) != 1) {
        shiny::showNotification("Computing the landscape failed; try again later.",
                                type = "error", duration = NULL)
      } else {
        rv$landscape <- res
        rv$landscape_label <- "Computed for your site"
        rv$landscape_key <- rv$job_key
      }
      rv$job <- NULL
    })
  })

  output$landscape_status <- shiny::renderUI({
    job <- rv$job
    if (!is.null(job)) {
      shiny::invalidateLater(1500)
      return(shiny::tags$p(class = "small text-muted", role = "status",
                           "Computing landscape... ", landscape_job_progress(job)))
    }
    if (is.null(rv$landscape)) {
      return(shiny::tags$p(class = "small", "No landscape yet."))
    }
    shiny::tags$p(class = "small", shiny::tags$strong(rv$landscape_label))
  })

  # --- simulate -----------------------------------------------------------------
  y_inputs <- shiny::reactive(list(
    capacity_mw = input$capacity_mw, footprint_ha = input$footprint_ha,
    panel_mount = input$panel_mount, panel_height_min_m = input$panel_height_min_m,
    row_spacing_m = input$row_spacing_m, fence_type = input$fence_type,
    wildlife_permeable_fence = input$wildlife_permeable_fence,
    vegetation_cover = input$vegetation_cover,
    vegetation_mgmt = input$vegetation_mgmt, lighting = input$lighting))

  shiny::observeEvent(input$simulate, {
    m <- rv$model
    if (!is.null(m$error)) {
      shiny::showNotification(m$error, type = "error")
      return()
    }
    if (is.null(rv$landscape)) {
      shiny::showNotification("Compute the landscape or pick an archetype first.",
                              type = "warning")
      return()
    }
    area <- if (identical(input$z_source, "site")) drawn_area() else NA_real_
    base <- build_scenario(y_inputs(), rv$landscape, area)
    rv$result_base <- base
    rv$result <- simulate(m, base)
  })

  output$extrapolation_banner <- shiny::renderUI({
    r <- rv$result
    shiny::req(r)
    if (!isTRUE(r$extrapolation$extrapolating[1])) return(NULL)
    shiny::tags$div(
      class = "alert alert-warning alert-extrapolation mt-2", role = "alert",
      shiny::tags$strong("Extrapolation: "),
      "this combination of design and landscape lies outside the training data. ",
      "See Caveats.")
  })
  output$summary_table <- shiny::renderTable({
    shiny::req(rv$result)
    summary_table(rv$result$predictions)
  }, striped = TRUE, na = "")
  output$alternatives_table <- shiny::renderTable({
    shiny::req(rv$result)
    alternatives_table(rv$result$predictions)
  }, na = "")
  output$summary_plot <- shiny::renderPlot({
    shiny::req(rv$result)
    p <- rv$result$predictions
    p <- p[p$scenario %in% c("Your design", "No facility"), ]
    shiny::req(nrow(p) > 0)
    ggplot2::ggplot(p, ggplot2::aes(x = .data$rate_per_100, y = .data$scientific_name,
                                    colour = .data$scenario)) +
      ggplot2::geom_pointrange(ggplot2::aes(xmin = .data$lower, xmax = .data$upper),
                               position = ggplot2::position_dodge(width = 0.5)) +
      ggplot2::scale_colour_manual(values = c("Your design" = "#dd7527",
                                              "No facility" = "#33394c")) +
      ggplot2::labs(x = "Detections per 100 camera-days (80% interval)",
                    y = NULL, colour = NULL) +
      ggplot2::theme_minimal(base_size = 13) +
      ggplot2::theme(legend.position = "top")
  }, height = function() 120 + 40 * max(1, length(rv$model$released)))

  output$caveats <- shiny::renderUI(caveats_ui(rv$model, rv$result, settings$nlcd_year))
  output$caveats_about <- shiny::renderUI(caveats_ui(rv$model, NULL, settings$nlcd_year))

  output$download_csv <- shiny::downloadHandler(
    filename = function() paste0("solar-camtrap-simulation-", Sys.Date(), ".csv"),
    content = function(file) {
      shiny::req(rv$result)
      utils::write.csv(download_frame(rv$model, rv$result_base, rv$result), file,
                       row.names = FALSE)
    })

  session$onSessionEnded(function() {
    job <- shiny::isolate(rv$job)
    if (!is.null(job) && job$is_alive()) job$kill()
  })
}
