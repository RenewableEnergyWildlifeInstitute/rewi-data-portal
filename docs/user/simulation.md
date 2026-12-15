# Simulation app

The simulation app, the Solar facility camera-trap simulator, estimates
what wildlife camera traps would detect at a planned solar facility. It
answers this question:

> If I place a solar facility in region X, with building and management
> methods Y, in landscape Z, what wildlife would I expect camera traps to
> detect?

The app is at `/apps/solar-camtrap-sim/`, and in the **Apps and insights**
gallery under **Explore**. You must be logged in to use it. It is a
screening tool for comparing siting and management options and for finding
questions worth studying. It does not replace site surveys or regulatory
assessment.

![The simulator, with the region (X), building and management (Y) and landscape (Z) inputs on the left, and the map and results on the right. This demo portal has no fitted model yet, so the app says so instead of showing predictions.](../assets/screenshots/simulation.png){ .screenshot }

## The model

The portal fits the model once a week, from the data
[contributed to the Evidence Warehouse](tiers.md#contributing-to-the-evidence-warehouse). On a new portal, the
app says that no fitted model is available until the first fit has run.

The app shows a species only when at least 5 studies from 3 owners
detected it, the same rule as on the
[dashboards](dashboards.md#the-5-studies-from-3-owners-rule). A missing
species does not mean that the species is absent, only that the portal
does not yet hold enough shared data about it. The app never reads
anyone's rows. It reads only the fitted model, precomputed landscape
covariates and published summaries.

## Running a simulation

To simulate a facility:

1. Open **Region (X)**. In **Pick a region by**, choose **State**, **Bird
   Conservation Region** or **EPA Level III ecoregion**, and then the
   region.
2. Select a point on the map to place the facility, or draw its outline
   with the polygon or rectangle tool. If you do neither, the app uses a
   point inside the region. A point stands for a facility of the size
   given in **Footprint (ha)**.
3. Open **Build and management (Y)**, and describe the facility, as
   explained in [Building and management inputs](#building-and-management-inputs).
4. Open **Landscape (Z)**, and choose one of:
    - **Compute for my site**, then select **Compute landscape**. The app
      measures land cover, terrain, climate, water and proximity at 400,
      1,600, 3,000 and 12,000 m around the footprint. A new site takes a
      few minutes, and a site computed before is instant.
    - **Use a landscape archetype**, then choose an **Archetype**: a
      precomputed typical landscape, such as Mojave desert scrub (NV). An
      archetype is instant and useful for comparisons.
5. Select **Simulate**.

## Reading the results

The results are expected detections per 100 camera-days, with an 80%
interval. The interval covers both the model's uncertainty and the
variation between studies, so a new study at a facility like yours would
usually fall inside it. The results have three tabs:

| Tab | Shows |
|---|---|
| **By species** | For each species, the detections for **Your design** and for **No facility**, the same landscape without the facility, and the **Change vs no facility** |
| **Alternative management** | Your design with one choice changed: each other kind of vegetation management, and the opposite wildlife-permeable fence setting |
| **Caveats** | The limits of the model, and warnings about your scenario |

The **Model card** page, in the top bar, describes the training data, the
date of the fit, the species shown, and the intended use. **Download CSV**
saves every scenario and species with the inputs that produced them.

If your inputs lie outside the range of the training data, an
**Extrapolation** warning appears below the map. The app gives it when the
Mahalanobis distance of your inputs is above the 95th percentile of the
training sites. Treat such predictions as a guess, not an estimate.

## Building and management inputs

The **Build and management (Y)** inputs are:

| Input | Meaning |
|---|---|
| **Capacity (MW)** | The nameplate capacity |
| **Footprint (ha)** | The fenced area |
| **Panel mount** | Fixed tilt, single-axis tracker, dual-axis tracker or other |
| **Minimum panel height (m)** | The height of the lowest edge of the panels above the ground |
| **Row spacing (m)** | The distance between panel rows |
| **Fence type** | None, chain link, woven wire, agricultural, wildlife-friendly or other |
| **Wildlife-permeable fence** | Whether the fence has gaps or raised sections for wildlife |
| **Vegetation cover** | Bare gravel, turf grass, native grassland, pollinator habitat, cropland or other |
| **Vegetation management** | Mow, graze, herbicide, pollinator planting or none |
| **Lighting** | None, motion-activated, dusk to dawn or other |

The current model does not use every input, and the **Caveats** tab lists
those it ignores. The inputs use the same terms as the facility data that
owners upload, so that later models can learn from real facilities.

## Limits

Keep these limits in mind:

- The model is correlational: a negative binomial mixed model of
  detections per camera-day for each species. It describes patterns, not
  causes.
- Detection is not abundance. Detection rates depend on camera placement,
  camera model, settings and season, as well as on the animals.
- The model knows only the regions, designs and landscapes that its
  training studies cover.
- The landscape inputs use NLCD land cover, so they exist only for the
  contiguous United States.
- Computing a new landscape downloads public raster data. If a source is
  down, the app reports that covariate as unavailable, and an archetype
  may be the better choice.

Send questions about the model to the REWI science team through the
**Contact** link in the portal's footer.
