library(shiny)
library(leaflet)
library(sf)
library(dplyr)

# Source the extraction logic
source("./extraction-logic.R")

# Resolve an example data path. Tries (1) most-recent $ofile in the call stack
# (server.R's own location when sourced), then (2) wd-relative paths.
.resolve_example_path <- function(filename) {
  this_file <- NULL
  for (f in sys.frames()) {
    of <- tryCatch(f$ofile, error = function(e) NULL)
    if (!is.null(of) && is.character(of) && length(of) == 1L) this_file <- of
  }
  candidates <- character(0)
  if (!is.null(this_file)) {
    candidates <- file.path(dirname(this_file), "..", "data", "example", filename)
  }
  candidates <- c(candidates,
                  file.path("..", "data", "example", filename),
                  file.path("data", "example", filename))
  for (p in candidates) if (file.exists(p)) return(normalizePath(p))
  normalizePath(candidates[[1]], mustWork = FALSE)
}

.example_kml <- .resolve_example_path("test_poly.kml")
.example_pts_geojson <- .resolve_example_path("test_pts.geojson")

# ---------------------------------------------------------------------------
# NLCD colour palette (standard MRLC colours for display)
# ---------------------------------------------------------------------------
nlcd_colors <- c(
  "11" = "#466b9f", "12" = "#d1def8",
  "21" = "#dec5c5", "22" = "#d99282", "23" = "#eb0000", "24" = "#ab0000",
  "31" = "#b3ac9f",
  "41" = "#68ab5f", "42" = "#1c5f2c", "43" = "#b5c58f",
  "52" = "#ccb879",
  "71" = "#dfdfc2",
  "81" = "#ab6c28", "82" = "#dcd939",
  "90" = "#b8d9eb", "95" = "#6c9fb8"
)

nlcd_labels <- c(
  "11" = "Open Water",          "12" = "Perennial Ice/Snow",
  "21" = "Developed, Open",     "22" = "Developed, Low",
  "23" = "Developed, Medium",   "24" = "Developed, High",
  "31" = "Barren Land",
  "41" = "Deciduous Forest",    "42" = "Evergreen Forest",
  "43" = "Mixed Forest",
  "52" = "Shrub/Scrub",
  "71" = "Grassland/Herbaceous",
  "81" = "Pasture/Hay",         "82" = "Cultivated Crops",
  "90" = "Woody Wetlands",      "95" = "Emergent Herbaceous Wetlands"
)

# Palette for buffer outline scales
buffer_palette <- c("#1b9e77", "#d95f02", "#7570b3", "#e7298a",
                    "#66a61e", "#e6ab02", "#a6761d", "#666666",
                    "#1f78b4", "#b2df8a")

server <- function(input, output, session) {

  # ---------------------------------------------------------------------------
  # Reactive state
  # ---------------------------------------------------------------------------
  values <- reactiveValues(
    features             = NULL,
    features_crs         = NULL,   # st_crs() of features, kept in sync below
    results              = NULL,
    status               = "Ready",
    log_lines            = character(0),
    # Prefetch state
    prefetched           = NULL,   # named list from prefetch_datasets()
    buffers              = NULL,   # buffer list to reuse after prefetch
    scales               = NULL,   # scales used
    # Validity tracking
    has_invalid_features = FALSE,
    invalid_count        = 0L
  )

  # ---------------------------------------------------------------------------
  # Logging helper — writes to both R console and the in-app log panel
  # ---------------------------------------------------------------------------
  append_log <- function(...) {
    msg <- paste0(...)
    ts  <- format(Sys.time(), "[%H:%M:%S] ")
    line <- paste0(ts, msg)
    message(line)
    isolate({
      values$log_lines <- c(values$log_lines, line)
    })
  }

  # ---------------------------------------------------------------------------
  # Console log output
  # ---------------------------------------------------------------------------
  output$consoleLog <- renderText({
    paste(values$log_lines, collapse = "\n")
  })

  # ---------------------------------------------------------------------------
  # NLCD year feedback (live-updates as user changes reference year / direction)
  # ---------------------------------------------------------------------------
  output$nlcd_year_feedback <- renderUI({
    req(input$reference_year)
    req(input$nlcd_direction)

    resolved <- resolve_nlcd_years(input$reference_year, input$nlcd_direction)

    msgs <- character(0)
    if ("pre" %in% names(resolved)) {
      if (!is.null(resolved$pre)) {
        msgs <- c(msgs, paste0("Pre: NLCD ", resolved$pre))
      } else {
        msgs <- c(msgs, "Pre: No NLCD year available before reference year")
      }
    }
    if ("post" %in% names(resolved)) {
      if (!is.null(resolved$post)) {
        msgs <- c(msgs, paste0("Post: NLCD ", resolved$post))
      } else {
        msgs <- c(msgs, "Post: No NLCD year available after reference year")
      }
    }

    if (!is.null(resolved$pre) && !is.null(resolved$post) &&
        resolved$pre == resolved$post) {
      msgs <- c(msgs, paste0("Note: Both resolve to NLCD ", resolved$pre))
    }

    tags$div(style = "font-size: 11px; color: #666; margin-top: 4px;",
             lapply(msgs, function(m) tags$div(m)))
  })

  # ---------------------------------------------------------------------------
  # Helper: build overlay group names from current state
  # ---------------------------------------------------------------------------
  current_overlay_groups <- function() {
    groups <- "Uploaded Features"

    if (!is.null(values$scales)) {
      for (s in sort(values$scales)) {
        groups <- c(groups,
                    if (s == 0) "Polygons (0 m)" else paste0("Buffers ", s, " m"))
      }
    }

    if (!is.null(values$prefetched) && !is.null(values$scales)) {
      for (var in names(values$prefetched)) {
        pf <- values$prefetched[[var]]
        if (is_vector_dataset(var)) {
          # Vector datasets get one overlay group
          if (!is.null(pf$features)) {
            groups <- c(groups, dataset_label(var))
          }
        } else if (!is.null(pf$raster)) {
          # Raster datasets get one group per buffer scale
          for (s in sort(values$scales)) {
            s_label <- if (s == 0) "0 m" else paste0(s, " m")
            groups <- c(groups, paste0(dataset_label(var), " (", s_label, ")"))
          }
        }
      }
    }

    groups
  }

  # ---------------------------------------------------------------------------
  # Helper: rebuild layers control
  # ---------------------------------------------------------------------------
  rebuild_layers_control <- function(proxy) {
    proxy %>%
      clearControls() %>%
      addLayersControl(
        baseGroups = c("CartoDB (Light)", "ESRI World Imagery", "OpenStreetMap"),
        overlayGroups = current_overlay_groups(),
        position = "topleft",
        options = layersControlOptions(collapsed = TRUE)
      )
  }

  # ---------------------------------------------------------------------------
  # Helper: add cropped raster overlays to the map (called once after prefetch)
  #
  # Creates one raster image layer per variable × buffer scale, but only ONE
  # legend per variable.  A small JS handler shows/hides each legend whenever
  # any of that variable's buffer layers is toggled on or off.
  # ---------------------------------------------------------------------------
  add_raster_overlays <- function() {
    req(values$prefetched)
    req(values$buffers)
    req(values$scales)

    proxy <- leafletProxy("map")

    # Track which variable group names map to which legend id
    # so the JS handler can link them.
    var_group_map <- list()  # var -> character vector of group names

    for (var in names(values$prefetched)) {
      pf <- values$prefetched[[var]]
      if (is.null(pf$raster)) next

      r     <- pf$raster
      r_crs <- crs(r)

      # --- Build a single palette from the full raster (before cropping) ---
      legend_id <- paste0("legend_", var)

      if (is_categorical_dataset(var)) {
        all_vals <- unique(terra::values(r))
        all_vals <- sort(all_vals[!is.na(all_vals)])
        val_chars <- as.character(as.integer(all_vals))
        cols <- ifelse(val_chars %in% names(nlcd_colors),
                       nlcd_colors[val_chars], "#cccccc")
        shared_pal <- colorFactor(palette = cols, domain = all_vals,
                                  na.color = "transparent")
      } else {
        full_range <- range(terra::values(r), na.rm = TRUE)
        shared_pal <- colorNumeric(palette = "viridis", domain = full_range,
                                   na.color = "transparent")
      }

      grp_names <- character(0)

      # --- Add one raster image per buffer scale ---
      for (s in values$scales) {
        s_label <- if (s == 0) "0 m" else paste0(s, " m")
        grp     <- paste0(dataset_label(var), " (", s_label, ")")
        grp_names <- c(grp_names, grp)

        buf_sf   <- values$buffers[[as.character(s)]]
        buf_proj <- st_transform(buf_sf, st_crs(r_crs))
        buf_union <- st_union(buf_proj)

        r_cropped <- tryCatch({
          rc <- terra::crop(r, vect(buf_union))
          terra::mask(rc, vect(buf_union))
        }, error = function(e) NULL)

        if (is.null(r_cropped)) next

        r_ll <- tryCatch(
          terra::project(r_cropped, "EPSG:4326", method = "near"),
          error = function(e) r_cropped
        )

        proxy <- proxy %>%
          clearGroup(grp) %>%
          addRasterImage(r_ll, colors = shared_pal, opacity = 0.6,
                         group = grp, project = FALSE,
                         maxBytes = 16 * 1024 * 1024) %>%
          hideGroup(grp)
      }

      var_group_map[[var]] <- grp_names

      # --- Add one shared legend per variable (hidden initially) ---
      if (is_categorical_dataset(var)) {
        proxy <- proxy %>%
          addLegend(position = "topright", pal = shared_pal,
                    values = all_vals,
                    title = dataset_label(var),
                    labFormat = labelFormat(transform = function(x) {
                      lbl <- nlcd_labels[as.character(as.integer(x))]
                      ifelse(is.na(lbl), as.character(as.integer(x)), lbl)
                    }),
                    layerId = legend_id, className = paste0("legend-", var))
      } else {
        proxy <- proxy %>%
          addLegend(position = "topright", pal = shared_pal,
                    values = full_range,
                    title = dataset_label(var),
                    layerId = legend_id, className = paste0("legend-", var))
      }
    }

    # Include hydro legend group in var_group_map if hydro features exist
    if (!is.null(values$prefetched[["hydro"]]) &&
        !is.null(values$prefetched[["hydro"]]$features)) {
      var_group_map[["hydro"]] <- dataset_label("hydro")
    }

    # Include transportation legend group if transport features exist
    if (!is.null(values$prefetched[["transportation"]]) &&
        !is.null(values$prefetched[["transportation"]]$features)) {
      var_group_map[["transportation"]] <- dataset_label("transportation")
    }

    rebuild_layers_control(proxy)

    # --- Inject JS to toggle legend visibility based on active layers ---
    # Build a JSON mapping: legend CSS class -> array of group names
    if (length(var_group_map) > 0) {
      js_map_entries <- vapply(names(var_group_map), function(var) {
        groups_json <- paste0('"', var_group_map[[var]], '"', collapse = ",")
        paste0('"legend-', var, '": [', groups_json, ']')
      }, character(1))
      js_map <- paste0("{", paste(js_map_entries, collapse = ","), "}")

      js_code <- sprintf("
        (function() {
          var map = HTMLWidgets.find('#map').getMap();
          var legendGroups = %s;
          var activeGroups = {};

          function updateLegends() {
            for (var cls in legendGroups) {
              var groups = legendGroups[cls];
              var visible = groups.some(function(g) { return !!activeGroups[g]; });
              var els = document.getElementsByClassName(cls);
              for (var i = 0; i < els.length; i++) {
                els[i].style.display = visible ? '' : 'none';
              }
            }
          }

          map.on('overlayadd', function(e) {
            activeGroups[e.name] = true;
            updateLegends();
          });
          map.on('overlayremove', function(e) {
            delete activeGroups[e.name];
            updateLegends();
          });

          // Hide all legends initially
          updateLegends();
        })();
      ", js_map)

      # Use shinyjs-free approach: inject via tags. Remove any previously injected
      # copy first — without this, every extraction run appends another <script>
      # and stacks duplicate overlayadd/overlayremove handlers on the same map.
      removeUI(selector = "#legend-toggle-script", immediate = TRUE)
      insertUI(
        selector = "body",
        where = "beforeEnd",
        ui = tags$script(id = "legend-toggle-script", HTML(js_code)),
        immediate = TRUE
      )
    }
  }

  # ---------------------------------------------------------------------------
  # Helper: add NHDPlus HR flowline overlays to the map
  # ---------------------------------------------------------------------------
  add_hydro_overlays <- function() {
    if (is.null(values$prefetched[["hydro"]])) return()
    if (is.null(values$prefetched[["hydro"]]$features)) return()

    fl <- values$prefetched[["hydro"]]$features
    fl_ll <- st_transform(fl, 4326)

    # Classify headwater (Strahler order 1) vs non-headwater
    fl_ll$is_headwater <- !is.na(fl_ll$StreamOrde) & fl_ll$StreamOrde == 1

    grp <- dataset_label("hydro")
    proxy <- leafletProxy("map")

    hw  <- fl_ll[fl_ll$is_headwater, ]
    nhw <- fl_ll[!fl_ll$is_headwater, ]

    proxy <- proxy %>% clearGroup(grp)

    # Non-headwater streams (thicker, darker blue)
    if (nrow(nhw) > 0) {
      proxy <- proxy %>%
        addPolylines(data = nhw,
                     color = "#0D47A1", weight = 2.5, opacity = 0.8,
                     popup = ~paste0(
                       ifelse(is.na(GNIS_Name), "Unnamed", GNIS_Name),
                       " (Order ", StreamOrde, ")"),
                     group = grp)
    }

    # Headwater streams (thinner, lighter blue)
    if (nrow(hw) > 0) {
      proxy <- proxy %>%
        addPolylines(data = hw,
                     color = "#42A5F5", weight = 1.5, opacity = 0.7,
                     popup = ~paste0(
                       ifelse(is.na(GNIS_Name), "Unnamed", GNIS_Name),
                       " (Order 1 — Headwater)"),
                     group = grp)
    }

    # Add legend for stream types
    proxy <- proxy %>%
      addLegend(position = "topright",
                colors = c("#42A5F5", "#0D47A1"),
                labels = c("Headwater (Order 1)", "Non-headwater (Order 2+)"),
                title = "Stream Type",
                layerId = "legend_hydro",
                className = "legend-hydro") %>%
      hideGroup(grp)
  }

  # ---------------------------------------------------------------------------
  # Helper: add USGS Transportation overlays to the map
  # ---------------------------------------------------------------------------
  add_transport_overlays <- function() {
    if (is.null(values$prefetched[["transportation"]])) return()
    if (is.null(values$prefetched[["transportation"]]$features)) return()

    feat <- values$prefetched[["transportation"]]$features
    feat_ll <- st_transform(feat, 4326)

    grp <- dataset_label("transportation")
    proxy <- leafletProxy("map") %>% clearGroup(grp)

    # Color mapping by road type slug
    road_colors <- c(
      highway    = "#e31a1c",
      secondary  = "#ff7f00",
      connecting = "#cab2d6",
      local      = "#999999",
      ramp       = "#fb9a99",
      fourwd     = "#b15928",
      trail      = "#b15928",
      railroad   = "#252525"
    )
    road_dash <- c(
      highway = NULL, secondary = NULL, connecting = NULL, local = NULL,
      ramp = NULL, fourwd = "5,5", trail = "3,6", railroad = "8,4"
    )
    road_weights <- c(
      highway = 3, secondary = 2.5, connecting = 2, local = 1.5,
      ramp = 1.5, fourwd = 1.5, trail = 1, railroad = 2
    )

    for (slug in names(road_colors)) {
      sub <- feat_ll[feat_ll$road_type == slug, ]
      if (nrow(sub) == 0) next

      col <- road_colors[[slug]]
      wt  <- road_weights[[slug]]
      dash <- if (!is.null(road_dash[[slug]])) road_dash[[slug]] else NULL

      proxy <- proxy %>%
        addPolylines(data = sub,
                     color = col, weight = wt, opacity = 0.7,
                     dashArray = dash,
                     popup = ~paste0(
                       ifelse(is.na(name), "Unnamed", name),
                       " (", road_type_label, ")"),
                     group = grp)
    }

    # Add legend
    legend_colors <- unname(road_colors)
    legend_labels <- c("Highways", "Secondary", "Connecting", "Local",
                       "Ramps", "4WD", "Trails", "Railroads")

    proxy <- proxy %>%
      addLegend(position = "topright",
                colors = legend_colors,
                labels = legend_labels,
                title = "Road Type",
                layerId = "legend_transportation",
                className = "legend-transportation") %>%
      hideGroup(grp)
  }

  # ---------------------------------------------------------------------------
  # Load Example Data
  # ---------------------------------------------------------------------------
  load_example_file <- function(path, name) {
    values$prefetched <- NULL
    values$buffers    <- NULL
    values$scales     <- NULL
    values$results    <- NULL
    values$log_lines  <- character(0)

    append_log("Loading example data: ", name)

    withProgress(message = "Loading example data...", value = 0, {
      tryCatch({
        if (!file.exists(path))
          stop("Example file not found: ", path)
        values$features <- ingest_features(path, name)

        if (is.null(values$features)) {
          values$status <- "No valid features found in example file."
          append_log("WARNING: No features extracted from example file.")
        } else {
          values$status <- paste("Loaded", nrow(values$features), "example features.")
          append_log("Loaded ", nrow(values$features), " example features.")
        }
      }, error = function(e) {
        values$status <- paste("Error loading example:", e$message)
        append_log("ERROR: ", e$message)
      })
    })
  }

  observeEvent(input$load_example, {
    load_example_file(.example_kml, "test_poly.kml")
  })

  observeEvent(input$load_example_pts, {
    load_example_file(.example_pts_geojson, "test_pts.geojson")
  })

  # ---------------------------------------------------------------------------
  # File Upload
  # ---------------------------------------------------------------------------
  observeEvent(input$files, {
    req(input$files)

    # Reset state on new upload
    values$prefetched <- NULL
    values$buffers    <- NULL
    values$scales     <- NULL
    values$results    <- NULL
    values$log_lines  <- character(0)

    append_log("File upload received: ", paste(input$files$name, collapse = ", "))

    withProgress(message = "Reading uploaded files...", value = 0, {
      tryCatch({
        values$features <- ingest_features(input$files$datapath, input$files$name)

        if (is.null(values$features)) {
          values$status <- "No valid features found in uploaded files."
          append_log("WARNING: No valid features extracted.")
        } else {
          values$status <- paste("Loaded", nrow(values$features), "features.")
          append_log("Loaded ", nrow(values$features), " features.")
        }
      }, error = function(e) {
        values$status <- paste("Error loading files:", e$message)
        append_log("ERROR: ", e$message)
      })
    })
  })

  # ---------------------------------------------------------------------------
  # Base Map
  # ---------------------------------------------------------------------------
  output$map <- renderLeaflet({
    leaflet() %>%
      addProviderTiles(providers$CartoDB.Positron, group = "CartoDB (Light)") %>%
      addProviderTiles(providers$Esri.WorldImagery, group = "ESRI World Imagery") %>%
      addProviderTiles(providers$OpenStreetMap, group = "OpenStreetMap") %>%
      setView(lng = -100, lat = 45, zoom = 3) %>%
      addLayersControl(
        baseGroups = c("CartoDB (Light)", "ESRI World Imagery", "OpenStreetMap"),
        overlayGroups = c("Uploaded Features"),
        position = "topleft",
        options = layersControlOptions(collapsed = TRUE)
      )
  })

  # ---------------------------------------------------------------------------
  # Keep features_crs in sync with features. Downstream code (buffer fix,
  # extraction, map render) can read values$features_crs without re-deriving
  # it from the sf object.
  # ---------------------------------------------------------------------------
  observe({
    req(values$features)
    values$features_crs <- st_crs(values$features)
  })

  # ---------------------------------------------------------------------------
  # Geometry validity check — runs automatically whenever features change.
  # Updates has_invalid_features / invalid_count and logs the result.
  # ---------------------------------------------------------------------------
  observe({
    req(values$features)

    valid <- tryCatch(
      st_is_valid(values$features),
      error = function(e) {
        append_log("Validity check raised an error: ", e$message)
        rep(FALSE, nrow(values$features))
      })
    valid[is.na(valid)] <- FALSE
    n_invalid <- sum(!valid)
    n_total   <- length(valid)

    values$has_invalid_features <- n_invalid > 0
    values$invalid_count        <- as.integer(n_invalid)

    if (n_invalid > 0) {
      bad_uids <- values$features$uid[!valid]
      append_log("WARNING: ", n_invalid, " of ", n_total,
                 " feature(s) have invalid geometry: ",
                 paste(bad_uids, collapse = ", "))
      append_log("  Use 'Fix Invalid Polygons' or 'Fix Invalid via Buffer' to repair.")
    } else {
      append_log("Validity check: all ", n_total, " feature(s) OK.")
    }
  })

  # ---------------------------------------------------------------------------
  # Fix-invalid-polygons button: applies st_make_valid(), then re-casts to
  # MULTIPOLYGON. The validity observer above re-runs automatically and hides
  # the button when everything is valid.
  # ---------------------------------------------------------------------------
  observeEvent(input$fix_invalid, {
    req(values$features)

    append_log("Applying st_make_valid() to ", nrow(values$features), " feature(s) ...")

    fixed <- tryCatch({
      f <- st_make_valid(values$features)
      # st_make_valid may produce GEOMETRYCOLLECTIONs when splitting self-
      # intersecting polygons; extract the polygon parts.
      gc_mask <- st_geometry_type(f) == "GEOMETRYCOLLECTION"
      if (any(gc_mask)) {
        extracted <- st_collection_extract(f[gc_mask, ], "POLYGON")
        f <- rbind(f[!gc_mask, ], extracted)
      }
      tryCatch(st_cast(f, "MULTIPOLYGON"), error = function(e) f)
    }, error = function(e) {
      append_log("ERROR: st_make_valid failed: ", e$message)
      NULL
    })

    if (!is.null(fixed)) {
      values$features <- fixed
      append_log("Fix complete. ", nrow(values$features), " feature(s) after repair.")
    }
  })

  # ---------------------------------------------------------------------------
  # Alternate fix: buffer invalid features by a small value in the CRS's
  # native units. The magnitude doesn't matter — st_buffer's main job here is
  # to normalise topology and resolve self-intersections. We scale only
  # enough to be invisible at any practical extraction resolution.
  # ---------------------------------------------------------------------------
  observeEvent(input$buffer_invalid, {
    req(values$features, values$features_crs)

    valid <- tryCatch(st_is_valid(values$features),
                      error = function(e) rep(FALSE, nrow(values$features)))
    valid[is.na(valid)] <- FALSE
    if (all(valid)) {
      append_log("No invalid features to buffer.")
      return()
    }

    # Geographic CRS uses degrees, projected CRS uses meters/feet/etc. Pick a
    # value that is "tiny" in whatever units we have. Both are far below the
    # minimum extraction resolution (1 m raster cell).
    buf_dist <- if (sf::st_is_longlat(values$features_crs)) 1e-7 else 0.01
    n_bad <- sum(!valid)
    append_log("Buffering ", n_bad, " invalid feature(s) by ", buf_dist,
               " (CRS native units) to normalise topology ...")

    fixed <- tryCatch({
      feats      <- values$features
      bad_feats  <- feats[!valid, ]
      good_feats <- feats[valid, ]

      bad_buf <- st_buffer(bad_feats, buf_dist)

      # Clean up any GEOMETRYCOLLECTION outputs (rare but possible)
      gc_mask <- st_geometry_type(bad_buf) == "GEOMETRYCOLLECTION"
      if (any(gc_mask)) {
        extracted <- st_collection_extract(bad_buf[gc_mask, ], "POLYGON")
        bad_buf <- rbind(bad_buf[!gc_mask, ], extracted)
      }
      bad_buf <- tryCatch(st_cast(bad_buf, "MULTIPOLYGON"),
                          error = function(e) bad_buf)

      rbind(good_feats, bad_buf)
    }, error = function(e) {
      append_log("ERROR: buffer fix failed: ", e$message)
      NULL
    })

    if (!is.null(fixed)) {
      values$features <- fixed
      append_log("Buffer fix complete. ", nrow(values$features), " feature(s).")
    }
  })

  # ---------------------------------------------------------------------------
  # Conditional UI: the fix buttons appear only when at least one feature is
  # invalid.
  # ---------------------------------------------------------------------------
  output$fixInvalidUI <- renderUI({
    if (!isTRUE(values$has_invalid_features)) return(NULL)
    tagList(
      tags$div(
        style = paste("color: #c62828; font-size: 11px; font-weight: 600;",
                      "margin-bottom: 4px;"),
        paste0(values$invalid_count,
               " invalid feature(s) detected — extraction may fail.")
      ),
      actionButton("fix_invalid", "Fix Invalid Polygons (st_make_valid)",
                   class = "btn-rewi-primary"),
      tags$div(style = "height: 6px;"),
      actionButton("buffer_invalid", "Fix Invalid via Buffer (st_buffer)",
                   class = "btn-rewi-primary"),
      hr()
    )
  })

  # ---------------------------------------------------------------------------
  # Map update on feature load — defensive against invalid geometries.
  # ---------------------------------------------------------------------------
  observe({
    req(values$features)

    tryCatch({
      feat_ll <- st_transform(values$features, 4326)
      bbox    <- st_bbox(feat_ll)
      if (any(is.na(bbox)) || any(is.infinite(bbox))) return()

      # Centroid computation can fail on invalid (self-intersecting) polygons;
      # render the polygons even if centroid markers can't be placed.
      centroids <- tryCatch(st_centroid(feat_ll), error = function(e) NULL)

      proxy <- leafletProxy("map") %>%
        clearGroup("Uploaded Features") %>%
        addPolygons(data = feat_ll,
                    color = "blue", weight = 2, opacity = 0.5,
                    fillOpacity = 0.2,
                    popup = ~uid,
                    group = "Uploaded Features")

      if (!is.null(centroids)) {
        proxy <- proxy %>%
          addCircleMarkers(data = centroids,
                           radius = 5, color = "red", fillOpacity = 0.8,
                           popup = ~uid,
                           group = "Uploaded Features")
      }

      proxy <- proxy %>%
        fitBounds(lng1 = as.numeric(bbox$xmin), lat1 = as.numeric(bbox$ymin),
                  lng2 = as.numeric(bbox$xmax), lat2 = as.numeric(bbox$ymax))

      rebuild_layers_control(proxy)
    }, error = function(e) {
      append_log("Map render error: ", e$message,
                 " (consider 'Fix Invalid Polygons')")
    })
  })

  # ---------------------------------------------------------------------------
  # Status Table
  # ---------------------------------------------------------------------------
  output$statusTable <- renderTable({
    data.frame(Status = values$status)
  })

  # ---------------------------------------------------------------------------
  # Run Extraction (button click)
  #
  # Phase 1: Generate buffers, prefetch all datasets, report status.
  # If any dataset failed, show a modal asking user to skip or abort.
  # Phase 2: Extract covariates from available (cached) rasters.
  # ---------------------------------------------------------------------------
  observeEvent(input$process, {
    req(values$features)
    req(input$variables)
    req(input$buffers)

    if (isTRUE(values$has_invalid_features)) {
      showNotification(
        paste0(values$invalid_count,
               " feature(s) still have invalid geometry. ",
               "Extraction may fail — consider clicking ",
               "'Fix Invalid Polygons' first."),
        type = "warning", duration = 10)
    }

    values$status     <- ""
    values$results    <- NULL
    values$prefetched <- NULL

    # --- Phase 1: Buffers + Prefetch ---
    withProgress(message = "Downloading data...", value = 0, {
      tryCatch({
        # --- Projection / CRS section ---
        # Reported to both the in-app console panel and the R server console.
        feat_crs   <- st_crs(values$features)
        feat_lbl   <- if (is.na(feat_crs)) "unknown" else
          if (!is.na(feat_crs$epsg)) paste0("EPSG:", feat_crs$epsg) else feat_crs$input
        append_log("=== Projection / CRS ===")
        append_log("Canonical working CRS: EPSG:5070 (NAD83 / Conus Albers, equal-area).")
        append_log("Uploaded features stored as: ", feat_lbl, ".")
        append_log("Buffering, raster/vector requests, and all area-sensitive ",
                   "extraction run in EPSG:5070.")
        append_log("Map display reprojects to EPSG:4326 at the leaflet draw boundary.")
        append_log("========================")

        # 1a. Resolve features based on feature type
        features_proc <- if (isTRUE(input$feature_type == "facility")) {
          append_log("Facility mode: merging all features into single footprint.")
          st_sf(uid = "facility",
                geometry = st_union(values$features),
                crs = st_crs(values$features))
        } else {
          values$features
        }
        # Retain the processed footprints for scalar (per-feature) predictors,
        # which operate on the shapes themselves rather than on buffers.
        values$features_proc <- features_proc

        # 1b. Generate Buffers
        scales <- as.numeric(input$buffers)
        append_log("Generating buffers: ", paste(scales, "m", collapse = ", "))
        setProgress(0.05, detail = "Generating buffers...")
        values$buffers <- generate_buffers(features_proc, scales)
        values$scales  <- scales
        append_log("Buffers generated.")

        # 1b. Add buffer outlines to map
        add_buffer_overlays()

        # 1c. Prefetch all datasets (one API call per variable)
        largest_buf <- values$buffers[[as.character(max(scales))]]
        vars <- input$variables
        pf   <- list()

        for (i in seq_along(vars)) {
          v <- vars[i]
          pct <- 0.1 + (i / length(vars)) * 0.7
          setProgress(pct, detail = paste0("Downloading ", dataset_label(v),
                                           " (", i, "/", length(vars), ") ..."))
          append_log("Downloading ", dataset_label(v), " ...")

          if (is_vector_dataset(v)) {
            # Vector-based dataset dispatch
            if (v == "hydro") {
              pf[[v]] <- fetch_hydro_features(largest_buf)
            } else if (v == "transportation") {
              pf[[v]] <- fetch_transport_features(largest_buf)
            }
            if (!is.null(pf[[v]]$features)) {
              append_log(dataset_label(v), " — downloaded OK (",
                         nrow(pf[[v]]$features), " features).")
            } else {
              append_log(dataset_label(v), " — FAILED: ", pf[[v]]$error)
            }

          } else if (v == "landcover" && length(input$nlcd_direction) > 0 &&
                     !is.null(input$reference_year)) {
            # Temporal landcover comparison: fetch one raster per direction
            resolved <- resolve_nlcd_years(input$reference_year, input$nlcd_direction)
            append_log("Resolved NLCD years — ",
                       paste(names(resolved), vapply(resolved, function(x)
                         if (is.null(x)) "none" else as.character(x), character(1)),
                         sep = ": ", collapse = ", "))

            for (dir in names(resolved)) {
              yr <- resolved[[dir]]
              if (is.null(yr)) {
                showNotification(
                  paste0("No NLCD year available for '", dir, "' direction. Skipped."),
                  type = "warning")
                next
              }
              key <- paste0("landcover_", dir)
              setProgress(pct, detail = paste0("Downloading NLCD ", yr, " (", dir, ") ..."))
              append_log("Downloading NLCD ", yr, " (", dir, ") ...")
              pf[[key]] <- fetch_raster_snippet(largest_buf, "landcover",
                                                resolution = as.numeric(input$resolution),
                                                nlcd_year = yr)
              pf[[key]]$nlcd_year <- yr
              if (!is.null(pf[[key]]$raster)) {
                append_log("NLCD ", yr, " (", dir, ") — downloaded OK.")
              } else {
                append_log("NLCD ", yr, " (", dir, ") — FAILED: ", pf[[key]]$error)
              }
            }

          } else {
            # Raster-based dataset (default path, also landcover with no direction)
            pf[[v]] <- fetch_raster_snippet(largest_buf, v,
                                               resolution = as.numeric(input$resolution))
            if (!is.null(pf[[v]]$raster)) {
              append_log(dataset_label(v), " — downloaded OK.")
            } else {
              append_log(dataset_label(v), " — FAILED: ", pf[[v]]$error)
            }
          }
        }

        # --- Prefetch per-buffer CSV predictor sources over the largest buffer ---
        preds <- input$predictors
        if ("hydro_area" %in% preds) {
          setProgress(0.85, detail = "Downloading NHD waterbodies/rivers ...")
          append_log("Downloading NHD waterbody/river polygons ...")
          wb <- fetch_waterbody_features(largest_buf)
          fl <- tryCatch(fetch_hydro_features(largest_buf),
                         error = function(e) list(features = NULL))
          wb$flowlines <- fl$features
          pf[["hydro_area"]] <- wb
          if (!is.null(wb$waterbodies) || !is.null(wb$rivers)) {
            append_log("Hydrography areas — downloaded OK.")
          } else {
            append_log("Hydrography areas — none/failed: ", wb$error)
          }
        }
        if ("cec" %in% preds) {
          setProgress(0.9, detail = "Downloading CEC NALCMS 2020 ...")
          append_log("Downloading CEC NALCMS 2020 land cover ...")
          pf[["cec"]] <- fetch_cec_landcover(largest_buf)
          if (!is.null(pf[["cec"]]$raster)) {
            append_log("CEC NALCMS 2020 — downloaded OK.")
          } else {
            append_log("CEC NALCMS 2020 — unavailable for this AOI: ",
                       pf[["cec"]]$error)
          }
        }

        values$prefetched <- pf

      }, error = function(e) {
        values$status <- paste("Download Error:", e$message)
        append_log("ERROR during download phase: ", e$message)
        return()
      })
    })

    req(values$prefetched)

    # --- Check for failures (raster or vector) ---
    # Predictor-module prefetch entries (hydro_area, cec) degrade to NA
    # gracefully, so they are excluded from the blocking failure modal.
    failed <- names(Filter(function(x) {
      is.null(x$raster) && is.null(x$features)
    }, values$prefetched))
    failed <- setdiff(failed, c("hydro_area", "cec"))

    if (length(failed) > 0) {
      failed_labels <- vapply(failed, dataset_label, character(1))
      showModal(modalDialog(
        title = "Some datasets are unavailable",
        tags$p("The following datasets could not be downloaded:"),
        tags$ul(lapply(seq_along(failed), function(i) {
          tags$li(tags$strong(failed_labels[i]), " — ",
                  values$prefetched[[failed[i]]]$error)
        })),
        tags$p("Would you like to continue the extraction with the available datasets,
                or cancel to adjust your selections?"),
        footer = tagList(
          actionButton("skip_and_continue", "Skip Unavailable & Continue",
                       class = "btn-rewi-primary"),
          modalButton("Cancel")
        ),
        easyClose = TRUE
      ))
    } else {
      run_extraction_phase()
    }
  })

  # ---------------------------------------------------------------------------
  # Helper: add buffer outline overlays (called once after buffer generation)
  # ---------------------------------------------------------------------------
  add_buffer_overlays <- function() {
    req(values$buffers)
    req(values$scales)

    proxy <- leafletProxy("map")

    for (i in seq_along(values$scales)) {
      s   <- values$scales[i]
      grp <- if (s == 0) "Polygons (0 m)" else paste0("Buffers ", s, " m")
      buf_ll <- st_transform(values$buffers[[as.character(s)]], 4326)
      col    <- buffer_palette[((i - 1) %% length(buffer_palette)) + 1]

      proxy <- proxy %>%
        clearGroup(grp) %>%
        addPolygons(data = buf_ll,
                    color = col, weight = 2, opacity = 0.7,
                    fillOpacity = 0.05, dashArray = if (s == 0) NULL else "5,5",
                    popup = ~paste0(uid, " (", s, " m)"),
                    group = grp) %>%
        hideGroup(grp)
    }

    rebuild_layers_control(proxy)
  }

  # ---------------------------------------------------------------------------
  # "Skip & Continue" from the modal
  # ---------------------------------------------------------------------------
  observeEvent(input$skip_and_continue, {
    removeModal()
    run_extraction_phase()
  })

  # ---------------------------------------------------------------------------
  # Phase 2: Extract covariates from cached rasters / vector features
  # ---------------------------------------------------------------------------
  run_extraction_phase <- function() {
    req(values$prefetched)
    req(values$buffers)

    # Predictor keys are handled by their own extraction block below, not the
    # generic raster/vector loop, so exclude them here.
    pred_keys <- c("hydro_area", "cec")
    available <- names(Filter(function(x) {
      !is.null(x$raster) || !is.null(x$features)
    }, values$prefetched))
    available <- setdiff(available, pred_keys)
    skipped <- names(Filter(function(x) {
      is.null(x$raster) && is.null(x$features)
    }, values$prefetched))
    skipped <- setdiff(skipped, pred_keys)

    if (length(skipped) > 0) {
      append_log("Skipping unavailable: ", paste(skipped, collapse = ", "))
    }

    if (length(available) == 0) {
      values$status <- "No datasets available for extraction."
      append_log("Nothing to extract — all datasets failed.")
      return()
    }

    withProgress(message = "Extracting covariates...", value = 0, {
      tryCatch({
        final_results <- list()
        # Scalar (one-row-per-uid) predictor tables. Declared here — not just in
        # the CSV-predictor block below — so the categorical loop can push the
        # NLCD dominant-cover label alongside the per-buffer area metrics.
        scalar_results <- list()
        n_avail <- length(available)

        # Combine both metric input groups
        lsm_metric_ids <- c(input$lsm_metrics_landscape, input$lsm_metrics_class)

        for (i in seq_along(available)) {
          var <- available[i]
          pct <- (i / n_avail)
          setProgress(pct, detail = paste0("Extracting ", dataset_label(var),
                                            " (", i, "/", n_avail, ") ..."))

          # --- Vector datasets (hydrography / transportation) ---
          if (is_vector_dataset(var)) {
            vec_features <- values$prefetched[[var]]$features
            if (var == "hydro") {
              append_log("Extracting stream lengths for ", dataset_label(var), " ...")
              var_results <- extract_hydro_covariates(values$buffers, vec_features)
            } else if (var == "transportation") {
              append_log("Extracting road lengths for ", dataset_label(var), " ...")
              var_results <- extract_transport_covariates(values$buffers, vec_features)
            }
            if (!is.null(var_results)) {
              final_results[[var]] <- var_results
              append_log(dataset_label(var), " extraction complete — ",
                         nrow(var_results), " rows.")
            }
            next
          }

          # --- Raster datasets ---
          raster_obj <- values$prefetched[[var]]$raster

          if (is_categorical_dataset(var)) {
            # Land cover (NLCD). Landscape metrics are optional (gated on the
            # metric selection); the CEC-style per-class + aggregate AREA metrics
            # (hectares) and the dominant-cover label are ALWAYS emitted. The
            # pre/post direction (from landcover_pre / landcover_post) is folded
            # into the column names -> forest_pre_400 / forest_post_400.
            if (length(lsm_metric_ids) > 0) {
              append_log("Extracting landscape metrics for ", dataset_label(var), " ...")
              lsm_results <- extract_landscape_metrics(
                values$buffers, raster_obj, var, metric_ids = lsm_metric_ids)
              if (!is.null(lsm_results)) {
                final_results[[paste0(var, "_lsm")]] <- lsm_results
                append_log(dataset_label(var), " landscape metrics — ",
                           nrow(lsm_results), " rows, ",
                           ncol(lsm_results) - 2, " metric columns.")
              }
            }

            dir_suffix <- sub("^landcover_?", "", var)          # "" | "pre" | "post"
            suffix_arg <- if (nzchar(dir_suffix)) dir_suffix else NULL
            append_log("Extracting NLCD land-cover class areas (ha) for ",
                       dataset_label(var), " ...")
            nlcd_area <- tryCatch(
              extract_nlcd_area_covariates(values$buffers, raster_obj, suffix = suffix_arg),
              error = function(e) {
                append_log("  NLCD area extract failed: ", e$message); NULL })
            if (!is.null(nlcd_area)) {
              final_results[[paste0(var, "_area")]] <- nlcd_area
              append_log(dataset_label(var), " class areas — ", nrow(nlcd_area),
                         " rows, ", ncol(nlcd_area) - 2, " metric columns.")
            }
            nlcd_dom <- tryCatch(
              extract_nlcd_dominant(values$buffers, raster_obj, suffix = suffix_arg),
              error = function(e) {
                append_log("  NLCD dominant extract failed: ", e$message); NULL })
            if (!is.null(nlcd_dom)) scalar_results[[paste0("nlcd_dom_", var)]] <- nlcd_dom

          } else if (is_terrain_dataset(var)) {
            # Elevation: landform metrics (mean elevation / slope / roughness).
            terrain_ids <- input$terrain_metrics
            if (length(terrain_ids) == 0) terrain_ids <- "elev_mean"  # always at least mean
            append_log("Extracting terrain metrics for ", dataset_label(var), " ...")
            var_results <- extract_terrain_covariates(
              values$buffers, raster_obj, var, metric_ids = terrain_ids)
            if (!is.null(var_results)) {
              final_results[[var]] <- var_results
              append_log(dataset_label(var), " terrain metrics — ",
                         nrow(var_results), " rows, ",
                         ncol(var_results) - 2, " metric column(s).")
            }
          } else {
            # Continuous rasters: zonal mean summary.
            append_log("Extracting zonal mean for ", dataset_label(var), " ...")
            var_results <- extract_covariates(values$buffers, raster_obj, var)
            if (!is.null(var_results)) {
              final_results[[var]] <- var_results
              append_log(dataset_label(var), " extraction complete — ",
                         nrow(var_results), " rows.")
            }
          }
        }

        # -------------------------------------------------------------------
        # CSV predictor modules (src/modules/*.R)
        #   per-buffer modules append LONG frames to final_results;
        #   scalar (per-feature) modules produce one-row-per-uid frames.
        # -------------------------------------------------------------------
        preds <- input$predictors

        if ("hydro_area" %in% preds && !is.null(values$prefetched[["hydro_area"]])) {
          ha <- values$prefetched[["hydro_area"]]
          append_log("Extracting hydrography areas (lakes/ponds/wetlands/streams) ...")
          har <- tryCatch(
            extract_hydro_area_covariates(values$buffers, ha$waterbodies,
                                          ha$rivers, ha$flowlines),
            error = function(e) {
              append_log("  hydro-area extract failed: ", e$message); NULL })
          if (!is.null(har)) final_results[["hydro_area"]] <- har
          riv <- tryCatch(extract_river12(values$features_proc, ha$rivers),
                          error = function(e) NULL)
          if (!is.null(riv)) scalar_results[["river"]] <- riv
        }
        if ("cec" %in% preds && !is.null(values$prefetched[["cec"]]$raster)) {
          cec_r <- values$prefetched[["cec"]]$raster
          append_log("Extracting CEC NALCMS 2020 class areas ...")
          cecl <- tryCatch(extract_cec_covariates(values$buffers, cec_r),
                           error = function(e) {
                             append_log("  CEC extract failed: ", e$message); NULL })
          if (!is.null(cecl)) final_results[["cec"]] <- cecl
          cecd <- tryCatch(extract_cec_dominant(values$buffers, cec_r),
                           error = function(e) NULL)
          if (!is.null(cecd)) scalar_results[["cec_dominant"]] <- cecd
        }

        feats <- values$features_proc
        if ("regions" %in% preds) {
          append_log("Extracting regions (BCR / ecoregions) ...")
          scalar_results[["regions"]] <- tryCatch(
            extract_region_covariates(feats), error = function(e) NULL)
        }
        if ("proximity" %in% preds) {
          append_log("Extracting proximity flags (coast / Great Lakes) ...")
          scalar_results[["proximity"]] <- tryCatch(
            extract_proximity_covariates(feats), error = function(e) NULL)
        }
        if ("dem" %in% preds) {
          append_log("Extracting DEM metrics (elevation / ruggedness / area) ...")
          scalar_results[["dem"]] <- tryCatch(
            extract_dem_covariates(feats), error = function(e) NULL)
        }
        if ("climate" %in% preds) {
          months <- suppressWarnings(as.integer(input$climate_months))
          months <- months[!is.na(months)]
          cvars  <- input$climate_vars
          if (length(months) > 0 && length(cvars) > 0) {
            append_log("Extracting CHELSA climate (", length(cvars), " var x ",
                       length(months), " month) ...")
            scalar_results[["climate"]] <- tryCatch(
              extract_climate_covariates(feats, months, cvars),
              error = function(e) NULL)
          }
        }

        # -------------------------------------------------------------------
        # Assemble ONE ROW PER SHAPE: per-buffer wide + scalar predictors
        # -------------------------------------------------------------------
        if (length(final_results) > 0 || length(scalar_results) > 0) {
          wide <- NULL
          if (length(final_results) > 0) {
            merged <- final_results[[1]]
            if (length(final_results) > 1) {
              for (j in 2:length(final_results)) {
                merged <- merge(merged, final_results[[j]],
                                by = c("uid", "buffer_scale"), all = TRUE)
              }
            }
            # Long (uid x buffer_scale) -> wide [variable]_[buffer] columns.
            wide <- pivot_results_wide(merged)
          }

          # Base = one row per uploaded shape; per-buffer wide + all scalar
          # predictor tables are joined on uid so each feature appears once.
          base <- data.frame(uid = unique(values$features_proc$uid),
                             stringsAsFactors = FALSE)
          if (!is.null(wide)) base <- merge(base, wide, by = "uid", all = TRUE)
          for (sr in scalar_results) {
            if (!is.null(sr) && nrow(sr) > 0) {
              base <- merge(base, sr, by = "uid", all.x = TRUE)
            }
          }
          values$results <- base

          n_skipped_msg <- if (length(skipped) > 0) {
            paste0(" (", length(skipped), " dataset(s) skipped)")
          } else ""
          values$status <- paste0("Extraction complete. ", nrow(values$results),
                                  " shape(s). Data ready for download.",
                                  n_skipped_msg)
          append_log("=== Extraction complete: ", nrow(values$results),
                     " shape(s), ", ncol(values$results) - 1,
                     " column(s) (wide) ===")

          # Add map overlays after extraction results are displayed
          add_raster_overlays()
          add_hydro_overlays()
          add_transport_overlays()
        } else {
          values$status <- "No data extracted."
          append_log("WARNING: Extraction produced no results.")
        }

      }, error = function(e) {
        values$status <- paste("Extraction Error:", e$message)
        append_log("ERROR during extraction: ", e$message)
      })
    })
  }

  # ---------------------------------------------------------------------------
  # Download button — only visible after results are available
  # ---------------------------------------------------------------------------
  output$downloadUI <- renderUI({
    req(values$results)
    tagList(
      downloadButton("downloadData", "Download CSV Results",
                     class = "btn-rewi-download"),
      hr()
    )
  })

  # ---------------------------------------------------------------------------
  # Download Handler
  # ---------------------------------------------------------------------------
  output$downloadData <- downloadHandler(
    filename = function() {
      paste0("extracted_covariates_", Sys.Date(), ".csv")
    },
    content = function(file) {
      req(values$results)
      append_log("Exporting ", nrow(values$results), " rows to CSV ...")
      write.csv(values$results, file, row.names = FALSE)
      append_log("CSV export complete.")
    }
  )
}
