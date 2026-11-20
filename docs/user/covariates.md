# Covariate extractor

The covariate extractor, the Spatial Covariate Extractor app, computes
landscape covariates at several buffer distances around sites that you
upload. It is the interactive version of the `rewicov` R package, formerly
spatCovExt, which also computes the landscape inputs of the
[simulation app](simulation.md).

!!! note
    The extractor needs about 2 GB of memory, so it is off on a standard
    installation. When a maintainer enables it, it appears in the **Apps
    and insights** gallery at `/apps/covariates/`, for logged-in users.
    [Deploying apps](../maintainer/apps.md) describes how to enable an app.

## Running an extraction

You need the outlines or locations of your sites in KMZ, KML, GeoJSON or
shapefile format. To extract covariates for them:

1. In **Upload Spatial Files (KMZ, KML, SHP, GeoJSON)**, choose your
   files. For a shapefile, choose all its files together, or a `.zip`
   file that contains them. The app turns points and lines into small
   polygons.
2. In **Feature Type**, choose **Individual turbines / sites** for one
   result per feature, or **Facility-wide (union all features)** to treat
   all the features as one site.
3. If the app reports invalid features, select **Fix Invalid Polygons
   (st_make_valid)**. If that does not repair them, select **Fix Invalid
   via Buffer (st_buffer)**.
4. Under **Buffer Scales (meters)**, choose the distances. The defaults
   are 400, 1,600, 3,000 and 12,000 m.
5. Under **Variables** and **Facility Predictors**, choose the covariates,
   as described in [Covariate choices](#covariate-choices).
6. Select **Run Extraction**. The **Console Log** shows the progress.
7. If some data sources cannot be downloaded, the app lists them. Select
   **Skip Unavailable & Continue** to go on without them, or **Cancel**.
8. Select **Download CSV Results**. The file has one row per site, and one
   column per covariate and buffer distance.

To try the app, select **Load example data (test_poly.kml)** in place of
step 1. The app keeps downloaded source data on the server, so a second
run over the same area is faster. It works in the CONUS Albers
projection, EPSG:5070.

## Covariate choices

The choices under **Variables** and **Facility Predictors** give these
covariates. Some choices open a panel of further settings:

| Choice | Gives |
|---|---|
| **Elevation (3DEP/CDEM)** | Mean elevation, slope and roughness in each buffer, chosen under **Terrain / Landform Metrics** |
| **Land Cover (NLCD/CCRS)** | The area of each class, the dominant class, and landscape metrics such as Shannon diversity, chosen under **Landscape Metrics**, which can also compare NLCD years |
| **Hydrography (NHDPlus HR)** | The length of streams in each buffer |
| **Structures (USGS/CanVec)** | The mean of the structures layer in each buffer |
| **Transportation (USGS TNM)** | The length of roads in each buffer |
| **Regions (BCR, ecoregions)** | The Bird Conservation Region and ecoregions, levels 1 to 3, of each site |
| **Climate (CHELSA monthly)** | Monthly 1981–2010 normals of precipitation, temperature and wind at each site, chosen under **Climate (CHELSA v2.1)** |
| **Hydrography areas (NHD lakes/ponds/wetlands)** | The area of lakes, ponds and wetlands, and the length of streams, in each buffer, in the United States only |
| **CEC NALCMS 2020 land cover** | The area of each of 19 North American land-cover classes in each buffer, and the dominant class |
| **Proximity flags (coast, Great Lakes)** | Whether each site is within 20 km of the coast or of the Great Lakes |
| **DEM metrics (elevation, ruggedness, area)** | The mean elevation and ruggedness within each site, and its area |

If the source of a **Facility Predictors** choice fails during a run, its
covariates are left empty and the run continues. Ridge and valley
position is not available.
