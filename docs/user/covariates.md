# Spatial covariate extractor

The covariate extractor is the interactive version of the `rewicov` R
package (formerly *spatCovExt*). It computes landscape covariates around a
site boundary that you upload, using the same functions the
[simulator](simulation.md) uses for its landscape (Z) inputs.

!!! warning "Not enabled by default"
    The extractor needs about 2 GB of memory, so it is off on a standard
    installation. When a maintainer enables it, it appears on the `/apps`
    gallery at **`/apps/covariates/`**, for logged-in users. See
    [Enabling the extractor](#enabling-the-extractor).

## Using it

1. **Upload a site boundary**: a KMZ, a zipped shapefile or GeoJSON. Points
   are buffered.
2. **Choose buffer scales.** The defaults are 400, 1,600, 3,000 and
   12,000 m, in the CONUS Albers projection (EPSG:5070).
3. **Choose covariate groups**:
    - land cover from NLCD 2021: the area of each class, and the dominant
      class;
    - elevation and terrain from 3DEP;
    - climate from CHELSA;
    - water bodies and streams from NHDPlus: their area and the distance
      to the nearest one;
    - proximity flags: within 20 km of the coast or of the Great Lakes;
    - region membership: state, county, Bird Conservation Region and EPA
      ecoregion.
4. **Run** the extraction and download the wide table: one row per site and
   one column per covariate and scale.

Results are cached on the server by geometry, so re-running the same site
is fast. Live data sources occasionally fail. The affected covariate is
then reported as unavailable instead of stopping the whole run.

Ridge and valley position (`extract_ridge_valley`) is not available in v1.

## Enabling the extractor

This is a maintainer task:

1. Set `enabled: true` on the `covariates` entry in `apps/registry.yaml`.
2. Regenerate the proxy routes with `python3 apps/tools/gen_caddy.py`, and
   commit `apps/generated/apps.caddy` with the registry change.
3. Start the container with the compose profile `apps-extra`:
   `deploy/bin/compose.sh --profile apps-extra up -d app-spatcovext`.
   Then reload the proxy.

Do all three together. A route without its container answers with a 502
error. See [Apps](../developer/apps.md) for the registry format.
