# Solar facility camera-trap simulator

The simulator answers the R25 question:

> If I place a solar facility in region **X**, with building and management
> methods **Y**, in landscape **Z**, what wildlife would I expect camera
> traps to detect?

It is at **`/apps/solar-camtrap-sim/`** (also on the `/apps` gallery) and
needs you to be logged in. It is an **exploratory** tool: use it to compare
designs and find questions worth studying, not to predict impacts at a
real site.

![The simulator: the region (X), build and management (Y) and landscape (Z) inputs on the left, the map and the results tabs on the right. On this fresh demo portal no model has been fitted yet, so the app says so instead of showing predictions.](../assets/screenshots/simulation.png){ .screenshot }

On a new portal the app says *No fitted model is available yet* until the
weekly model fit (`fit_sim_model.R`) has run once. That fit needs the nightly
covariate job to have run first. See [Apps](../developer/apps.md#the-shipped-apps).

## Inputs

### X: region

Under **Pick a region by**, choose **State**, **Bird Conservation Region**
or **EPA Level III ecoregion**, then the region itself. Then click the map to
place the facility, or draw its footprint. A point is turned into a polygon
with the footprint area you entered.

### Y: building and management

| Input | Meaning |
|---|---|
| Capacity (MW) | Nameplate capacity |
| Footprint (ha) | Fenced area |
| Panel mount | Fixed tilt, single-axis tracker, dual-axis tracker or other |
| Minimum panel height (m) | Lowest edge of the panels above the ground |
| Row spacing (m) | Distance between panel rows |
| Fence type | None, chain link, woven wire, agricultural, wildlife-friendly or other |
| Wildlife-permeable fence | Whether the fence has gaps or raised sections for wildlife |
| Vegetation cover | Bare gravel, turf grass, native grassland, pollinator habitat, cropland or other |
| Vegetation management | Mow, graze, herbicide, pollinator planting or none |
| Lighting | None, motion-activated, dusk to dawn or other |

Not every input enters the current model: the **Model card** lists the
ones that are recorded but not yet used. These inputs use the same vocabulary as the facility characteristics and
operations schedules that data owners upload, so the model can learn from
real facilities.

### Z: landscape

Choose one of:

- **Compute for my site**: select **Compute landscape**. The app measures
  land cover (NLCD), elevation, climate, water and proximity at 400, 1,600,
  3,000 and 12,000 m around the footprint. This can take a minute the first
  time. Results are cached, so the same footprint is fast afterwards.
- **Use a landscape archetype**: a precomputed typical landscape, such as
  "Mojave desert scrub (NV)" or "Corn Belt cropland (IL)". It is instant and
  useful for comparisons. The list is maintained in `apps/jobs/archetypes.csv`.

Then select **Simulate**.

## Reading the results

- **By species.** Expected detections **per 100 camera-days** for each
  species, with an **80% interval**. The interval covers both the model's
  uncertainty and the variation between studies: a new study at a facility
  like yours would usually land inside it.
- **Alternative management.** The same facility with "no facility"
  (the landscape alone) and with other vegetation-management choices, so you
  can see which inputs matter.
- **Extrapolation warning.** If your inputs are far from anything in the
  training data, the app warns that it is extrapolating. Specifically, it
  warns when the inputs' Mahalanobis distance is beyond the 95th percentile
  of the training data. Treat those predictions with particular caution.
- **Caveats** and the **Model card** tabs describe the training data (how
  many studies, owners and deployments), when the model was fitted, and its
  known limits.
- **Download CSV** saves the table.

## What is hidden, and why

The model is trained only on PUBLIC data and data whose owners allow
aggregate use. A species is shown only when its training data comes from
**at least 5 studies from 3 owners**, the same rule as the
[dashboards](dashboards.md#the-5-studies-from-3-owners-rule). If a species
you expected is missing, there is not yet enough shared data about it. It
does not mean the species is absent.

The app never reads anyone's rows. It reads only the fitted model,
precomputed covariates and published summaries.

## Limits

- **Correlational.** The model is a per-species negative-binomial mixed
  model of detections per camera-day, fitted weekly. It describes patterns
  in the data, not causes.
- **Detection, not abundance.** Camera-trap detection rates depend on
  placement, camera model and settings, as well as on animals.
- **Coverage.** The model only knows the regions, designs and landscapes
  its training studies cover. Watch for the extrapolation warning.
- **Land cover** uses NLCD, so the landscape inputs exist only for the
  contiguous United States.
- **Network sources.** Computing a new landscape fetches public rasters. If
  a source is down, that covariate is reported as unavailable and an
  archetype may be the better choice.

Questions about the model go to the REWI science team through the contact
page.
