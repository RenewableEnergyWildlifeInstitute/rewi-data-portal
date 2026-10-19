# Dashboards and maps

The portal summarises where data exists and what it holds without exposing
anyone's rows (R15, R24, R25).

| Page | Address | Who can see it |
|---|---|---|
| Home-page statistics | `/` | Everyone |
| Portal statistics | `/insights` | Everyone |
| US data coverage map | `/insights/coverage` | Everyone |
| Explore by state and species | `/insights/explore` | Logged-in users |
| Apps and insights gallery | `/apps` (also `/insights/apps`) | Everyone; each app has its own audience |
| Organization dashboard | `/organization/<name>/dashboard` | Members of that organization, see [Organization dashboard](../admin/org-dashboard.md) |

## Portal statistics (R24)

`/insights` and the home page show the number of datasets by access tier,
package type and validation state; organizations, projects and papers;
states covered; species detected, camera-trap days and GPS fixes.

Counts of **datasets** include PUBLIC and META-ONLY records, because their
metadata is public anyway. **Measures** taken from the data itself (species,
camera-trap days, GPS fixes) come from PUBLIC data only.

## US data coverage map (R15)

`/insights/coverage` shades each state by the number of datasets, projects,
facilities or deployments, filtered by package type and technology. A
**50 km hexagon** layer shows where data exists, as presence only, never
counts. It uses the same generalised locations as search, so no exact site
appears.

![The US coverage map, shaded by datasets per state, with the 50 km hexagon layer](../assets/screenshots/coverage.png){ .screenshot }

The same data is available to scripts from the API action
`rewi_stats_coverage`.

## Explore by state and species (R25)

Logged-in users see two tables on `/insights/explore`: studies, owners,
survey effort and package types per state, and species detections per
state or Bird Conservation Region. These use PUBLIC data plus data whose
owners allow [aggregate use](tiers.md#aggregate-use).

### The 5 studies from 3 owners rule

To protect contributors, a number is shown only when it comes from **at
least 5 studies owned by at least 3 organizations**. A study is a research
project, or a dataset that has no project. States and cells below the
threshold are drawn **hatched** and labelled *Fewer than 5 studies from 3
owners*.

National and regional totals add up only the cells that are shown. The
portal never puts a total next to a hidden cell, because the hidden number
could then be worked out by subtraction.

![The logged-in explore page, with released states and hatched suppressed states](../assets/screenshots/explore.png){ .screenshot }

## When the numbers change

The dashboards read summary tables that are rebuilt after every Warehouse
load and every night at 03:00 UTC. Results are cached for 10 minutes. A
brand-new portal shows *These dashboards are being prepared and will appear
after the next nightly update* until the first build has run.
