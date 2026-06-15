# Project: spatCovExt

This project provides a specialized R Shiny interface for automated spatial covariate extraction. Its primary purpose is to allow users to upload spatial features and fetch corresponding environmental data (elevation, land cover) from public APIs.

## Core Architecture

The system is modularized to separate data ingestion, API interaction, and UI logic:
- `src/extraction-logic.R`: Core Workflow. Handles ingestion of user-provided features (KMZ, SHP, GeoJSON) and orchestrates API calls to fetch raster covariates.
- `src/shiny-app/`: Interactive frontend for the extraction pipeline.
- `src/nwtd-funs.R`: Auxiliary Utility. Provides functions to fetch and cache the National Wind Turbine Database (NWTD), primarily used to generate examples or baseline data.
- `src/setup.R` & `src/requirements.R`: Environment initialization and dependency management.

## API-Driven Covariate Extraction

The primary workflow relies on Web Coverage Services (WCS) to fetch targeted raster "snippets" based on the bounding box of user features:

### 1. USGS Web Coverage Service (WCS)
- **Endpoint:** `https://www.mrlc.gov/geoserver/wcs`
- **Purpose:** Fetches National Land Cover Database (NLCD) layers (e.g., `NLCD_2021_Land_Cover_L48`).
- **Pattern:** Direct `httr::GET` requests using WCS 2.0.1 protocols.

### 2. NRCan Web Coverage Service (WCS)
- **Endpoint:** `https://maps.geogratis.gc.ca/wms/elevation`
- **Purpose:** Fetches Canadian Digital Elevation Model (CDEM) data.
- **Pattern:** Uses WCS 1.0.0 `GetCoverage` requests.

### 3. terrainr & Multi-Service Tiling
- **Purpose:** High-level abstraction for fetching elevation tiles from various USGS/ESRI services.
- **Usage:** Employed within `extraction-logic.R` as a fallback or primary elevation source via `terrainr::get_tiles`.

## Data Ingestion & Handling

- **Multi-File Shapefile Support:** The system now correctly handles "groups" of shapefiles uploaded via Shiny (e.g., matching `.shp`, `.dbf`, `.shx`, and `.prj` files). These are automatically staged in temporary directories to maintain sidecar file relationships during the `st_read` process.
- **Archive Support:** KMZ (auto-unzipping) and Shapefiles within ZIP archives continue to be supported.
- **Geometry Normalization:** All ingested features are normalized:
    - Non-polygon geometries (Points, Lines) are automatically converted to Polygons via convex hull calculations.
    - A 1m fallback buffer is applied to single points or collinear lines that do not form valid hulls.
    - All results are cast to `MULTIPOLYGON` for consistency.

## CRS & Spatial Management

- **Strict st_transform Usage:** All spatial transformations now use `st_transform()` combined with `st_crs()` to ensure coordinate reference system integrity. Direct datum/transformation string specifications have been removed in favor of EPSG codes or CRS objects.
- **WGS84 for APIs & Visualization:** Ingested data and processing AOIs are transformed to `st_crs(4326)` (WGS84) for Leaflet display, spatial checks (country boundaries), and API bounding box queries.
- **Projected Buffering:** Buffering operations default to `st_crs(5070)` (NAD83 / Conus Albers) to ensure accurate metric distances. This is performed within `generate_buffers` by projecting the input features before buffer application.
- **Extraction Alignment:** During the extraction phase, vector buffers are dynamically transformed to match the exact CRS of the fetched `SpatRaster` object (`crs(raster_obj)`) before calling `terra::extract`. This ensures 1:1 spatial alignment between geometry and pixel data.
- **Robust Ingestion:** Ingested features with missing CRS are defaulted to WGS84 with a warning, ensuring the pipeline continues while maintaining traceability.

## Key Dependencies

- `sf` & `terra`: Modern R stack for vector and raster operations.
- `httr`: Primary engine for all REST and WCS API interactions.
- `landscapemetrics`: Used to calculate landscape-level covariates from fetched land cover rasters.
- `rnaturalearth` & `rnaturalearthdata`: Used to determine feature locality (US vs. Canada) to route API requests to the appropriate national service.
